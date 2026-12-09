# 更新记录

版本号规则：`主.次.修订`。附属 mod 的手势基座依赖写的是 `[1.0.0,)`，
所以基座的修订号可以随便涨，主版本变了要同步改附属的 `shoushi_version`。

---

## v1.0.0 — 2026-12-09

首个正式版本。定位从"手势直接操作游戏"改为 **"手势基座 + 附属 mod"**：
基座只负责认手势并发事件，手势要做什么完全由附属决定。

### shoushi 1.0.0（手势基座）

**识别**
- MediaPipe Hands（Tasks API），8 种手势：
  握拳 / 张开手掌 / 剪刀手 / 三根手指 / 摇滚 / 食指 / 竖大拇指 / 捏合
- 规则判定基于关节夹角 + 手掌归一化比值，对旋转和手离镜头远近不敏感
- 滑动窗口投票（6 帧内 4 票）去抖

**打包**
- 内置 Python 3.11 运行时（`python-3.11.9-embed` + `mediapipe 0.10.35` +
  `numpy 2.4.6` + `opencv-python 5.1.0.95`）打进 jar，单 jar 开箱即用
- 首次启动后台解压到 `<游戏目录>/shoushi/runtime`（约 190 MB，实测约 3 秒）
- 体积优化：把 mediapipe 里的 `import matplotlib` 改成可选（-60 MB）
- jar：`shoushi-1.0.0-standalone.jar` 85.55 MB / `shoushi-1.0.0.jar` 25 KB（需外部 Python）

**交互**
- 摄像头预览窗口 384×288，始终置顶，显示骨架 + 识别结果 + 帧率
- 左上角 HUD：当前手势 + Python 连接状态
- `G` 键开关手势识别

**对外接口**
- 只有 `com.shoushi.gesture.api.GestureEvent`，发在 `MinecraftForge.EVENT_BUS`
- `START` / `STOP` 保证成对：换手势、开 GUI、关开关、Python 断流都会补发 STOP
- `setHandled()` 供多个附属之间协商优先级

**配置**（`config/shoushi-client.toml`）
`enabled` / `showHud` / `embeddedRuntime` / `preview` / `port` / `stableMs` / `staleMs` / `minConfidence`

### shoushi-jujutsu 1.0.0（附属示例）

- **张开手掌 → 《咒术映界》的「术式顺转·苍」**
- 手势保持 = 苍往外推（跟随视角），手放下 = 定点，和动画里手感一致
- 自动在快捷栏找 `jujutsuvfx:blue` 并切过去；找不到就提示一句并把手势空过去
- **不编译依赖 juju**，按注册名匹配。juju 升级/换端都不受影响
- 实现上必须用 `keyUse.setDown()` 而不是直接调 `gameMode.useItem` ——
  原版只在 `keyUse` 松开时才触发 `releaseUsingItem`，绕过去苍会松不了手

### 移除

原「手势 → 原版动作」整套功能删除：

`ActionType` / `GestureActions` 两个类，以及配置里的 `mappings` 表
（握拳挖掘、张掌放方块、竖拇指跳跃、食指潜行、摇滚疾跑、剪刀手切栏、
捏合丢物品、三指开背包）。

---

## 已验证 / 未验证

**已验证**
- Python 端：8 种手势分类器离线自测全过；真摄像头 + MediaPipe 跑通；
  TCP 心跳稳定（约 2 条/秒）；模型自动下载
- Mod 端：编译通过；Forge 1.20.1 服务端加载成功；
  单 jar 解压 → 拉起 Python → 摄像头 → TCP 全链路跑通（`EXTRACT_MS=2842`）
- 游戏内：三个 mod 加载、手势服务连接、预览窗口弹出正常
- 孤儿进程保护：硬杀 Java 后 Python 6 秒内退出

**未验证**
- 苍的实际释放效果（"松手定点"是否和手按右键完全一致）—— 还没在游戏里实测
- 手势在真实战斗节奏下的误触率

---

## 开发过程中踩过的坑

留档，免得以后重犯：

1. **`InetAddress.getLoopbackAddress()` 不可靠**
   JVM 带 `-Djava.net.preferIPv6Addresses=system` 时（ForgeGradle 和不少启动器都会加）
   它返回 `::1`，而 Python 只监听 `127.0.0.1` → 永远连不上。
   改成写死 `127.0.0.1`，Python 端同时监听两个回环栈。

2. **不能用 stdin EOF 做父进程看门狗**
   Windows 上线程里阻塞读管道会一直占着 GIL，把解释器冻死：
   进程活着、日志不输出、`import cv2` 永远不返回。
   改用 `kernel32!WaitForSingleObject` 挂父进程句柄（ctypes 调用会释放 GIL）。

3. **`Event.getPhase()` 是 Forge 基类已有的方法**
   自定义事件里再定义会编译失败，改名 `getStage()`。

4. **python-embed 的 `_pth` 不把脚本目录加进 `sys.path`**
   所以 `import gestures` 会失败，脚本里要手动 `sys.path.insert`。

5. **`.ps1` 不能写中文**
   Windows PowerShell 5.1 无 BOM 时按 ANSI 读，中文注释会把脚本结构搅坏。

6. **启动客户端不能用 `cmd /c` 重定向**
   光 classpath 就 8 KB 以上，超过 cmd 的 8191 上限。用 Java 的 `@argfile`。
