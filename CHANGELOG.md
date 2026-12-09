# 更新记录

版本号规则：`主.次.修订`。附属 mod 的手势基座依赖写的是 `[1.1.0,)`，
所以基座的修订号可以随便涨，主版本变了要同步改附属的 `shoushi_version`。

---

## v1.1.0 — 2026-12-09

主题：**把误触按住** + **把"视角动态"接上手**。

### 误触：三个根因，逐个修掉

先说结论 —— 只调阈值治不好，因为"鼠标手被认成张掌"是两个结构问题叠加：

1. **只跟踪一只手。** `num_hands=1` 时 MediaPipe 按置信度挑，鼠标那只手离镜头更近、
   更清晰，经常就是被选中的那只。→ 改成 `num_hands=2` + 新加的**选手机制**：
   先按激活区（手腕高度 / 手掌尺寸）过滤，再按 `--hand-policy` 挑（默认 `highest`，
   即举得最高的那只）。
2. **`OPEN_PALM` 完全不看拇指。** 手搭在鼠标上时四指是伸直的、拇指贴在侧面，
   四指角度和真张掌一模一样。→ 加**拇指硬条件**。合成手实测：真张掌
   `thumb_spread=0.61`、鼠标手 `0.20`，阈值 `0.45`，差 3 倍。
   还留了一个可选的 `--fan-angle`（食指/小指张开角度下限），默认关，等真机数据再定。
3. **不区分掌心 / 手背。** 手背摊开五根手指时，四指角度和拇指张开度都和真张掌一样 ——
   2D 关键点里根本没有"正反面"这个概念。→ 用 腕/食指根/小指根 三点张成掌心平面，
   取法线的 z 分量，再按 MediaPipe 的 Left/Right 翻符号，得到"朝镜头为正"的 `facing`。
   摊开的手（除拇指外伸 ≥2 指）如果 `facing < -palm_min`，一律判 `NONE`。
   真实录像上：掌心 facing 中位数 **+0.69**，手背落在 **-0.28 ~ -0.46**；
   47 帧"张掌"里 10 帧其实是手背，全部拦下。
4. **没有裕度、没有冷却。** `classify()` 以前永远返回 `1.0`，`minConfidence` 只能过滤
   投票比例，过滤不了"差一点点的姿势"。→ 新增**裕度置信度**（每条判据离阈值多远，
   取最小值），mod 端新增 `minMargin` 门槛；再新增 `cooldownMs`，手势结束后同一手势
   短时间内不再触发。

四层过滤现在的顺序：**掌心朝向 → 选手机制 → 投票（`window`/`votes`）→ 裕度（`minMargin`）
→ 稳定时长 + 冷却（`stableMs` / `cooldownMs`）**。

### 手控视角（H 键）

《咒术映界》的「苍」是跟着视角走的（服务端每 tick 算 `眼睛 + 视线 × reach`，
视线轴最多转 2.2°/tick）。手势只能按住右键、动不了视角，所以"苍的扫动"以前
完全取决于你另一只手怎么甩鼠标。

现在 base mod 可以把手翻译成视角：Python 每帧把掌心坐标一起发过来（30 Hz），
Java 端把"偏离画面中心多少"映射成每 tick 的 yaw/pitch 增量，带死区、平滑和
可调灵敏度。开关是 `H`，默认关，默认只在按着某个手势时才生效。

### 调参终于可以对着数据做

- `--record hands.jsonl`：每帧记录所有手的关键点、选中哪只、分类结果和裕度
- `tools/replay_hands.py`：离线回放，直接看"改这个阈值会拦掉多少帧"
- 所有分类阈值（`--finger-angle` / `--thumb-spread` / `--fan-angle` / …）
  都能在命令行改，不用重新打包 85 MB 的运行时

### 手控视角的两个手感修复

- **不再自己往下沉**：中位改成"开始转向那一刻手在哪"，而不是画面正中。
  人举手时手在下半屏，拿正中当零点等于一直往下压。
- 响应曲线从纯平方改成 40% 线性 + 60% 平方，中间行程更跟手；
  新增 `viewSteer.range`（手偏出画面多少算满速）。
- `yawSpeed` / `pitchSpeed` 默认 6.0/4.0 → 9.0/6.0（120°/s → 180°/s）。

### 按住手势时自动限速（新）

jujutsuvfx 的「苍」视线轴每 tick 最多转 **2.2°**（约 44°/s），是
`BlueGuidance.turn()` 里写死的常数 —— 它的 `VfxConfig` 只暴露了光照/闪光/音乐/
破坏/伤害百分比/领域时长，**没有苍的转速可调**。视角转得比它快，球就会落到后面。

于是加了 `viewSteer.capWhileHolding`（默认开）+ `holdTurnSpeed`（默认 2.0°/tick）：
**只在一个手势按着的时候**把 yaw+pitch 的**合计**角速度压到这个值，放开手势后
恢复 180°/s 的快转。这样既保留了平时的灵活，又保证施法时球贴在准星上。

### 预览窗口终于能关了

- 新增 `J` 键开关预览窗口；关窗口 / 按 Q 只是隐藏，识别继续跑
- 反向通道：mod 往同一条 TCP 连接上发 `{"cmd":"preview","on":bool}`，
  Python 心跳里带 `pv` 回报当前状态，所以按 J 永远是"把眼下的状态取反"

### 附属（shoushi-jujutsu 1.1.0）

- 出手前检查玩家是不是正在用别的东西（吃/喝/拉弓）—— 是就不抢
- STOP 时把快捷栏**切回原来那格**（前提是玩家自己没换过）——
  万一误触，至少手上的东西不会被换走

### 协议

JSON 一行一个对象，新增两个字段（老 mod 忽略它们也不会坏）：
- `m` 裕度 0~1
- `p` 选中那只手的掌心归一化坐标 `[x, y]`

### 破坏性 / 需要注意

- `OPEN_PALM` 判定变严（要拇指），**这是有意的**：万一你的拇指被判不直，
  张掌会不触发 —— 用 `--no-require-thumb` 可以退回旧行为对比
- `RUNTIME_VERSION` 2 → 3：内置模式首次启动会重新解压运行时
- 老配置文件里的 `stableMs` / `minConfidence` 不会被覆盖，新键以默认值追加
- mod 版本 1.0.0 → 1.1.0，附属的 `shoushi_version` 已同步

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

## v1.0.0 已验证 / 未验证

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

## v1.1.0 已验证 / 未验证

**已验证（离线）**
- `python/test_gestures.py`：31 条断言全过 —— 8 种手势、鼠标手必须判 `NONE`、
  手背朝镜头必须判 `NONE`、镜像歧义只由 handedness 消解、边界姿势裕度必须低于门槛、
  打开 `--fan-angle` 后并拢手指被拒、关掉拇指/掌心判据后误判能复现、
  5 条选手策略、平滑器投票与裕度
- **真实录像回归**（2672 帧 / 212 帧有手）：加掌心判据后 OPEN_PALM 从 47 帧降到 37 帧，
  被挡的 10 帧 facing 在 -0.28~-0.46，留下的 126 帧 facing 中位数 +0.69
- `tools/replay_hands.py`：用合成数据（40 帧真张掌 + 40 帧鼠标手）跑通，
  输出正确区分 40/40 张掌与 40/40 "四指伸直但没算成张掌"
- 两个工程 `gradle build` 通过（mod 1.1.0 / 30 KB，standalone 85 MB；addon 1.1.0 / 5.7 KB）
- `runtime.zip` 重建为 88.4 MB，解包确认 `app/gestures.py`、`app/gesture_server.py`
  是新版本，`--view-steer` / `--num-hands` / `palm_center` 都在

**未验证（要真机）**
- 真实摄像头下张掌带拇指的触发率 / 鼠标手拦截率
- `--hand-policy highest` 在真实画面（两只手同时入镜）里选中的是不是手势手
- 手控视角的灵敏度 / 死区 / 平滑手感，以及和鼠标同时用会不会别扭
- 苍的"松手定点"、以及举着张掌扫手时苍的实际观感
- `minMargin = 0.35` 这个默认值够不够松（可能偏严，用 `--record` 看了数据再定）

**这一版最该先做的一件事**：`run_server.bat --record hands.jsonl` 录 1 分钟，
把"鼠标手"和"真张掌"各录一段，再 `replay_hands.py` 看一遍。上面那两个"未验证"
里有一半能靠这段数据直接定下来。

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
