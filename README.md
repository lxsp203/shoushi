# Shoushi Gesture Control —— 用摄像头做手势，喂给别的 mod

把 MediaPipe Hands 识别出的手势，通过 Forge 事件交给附属 mod 去用。
**Forge 1.20.1 / 纯客户端 / 单 jar 开箱即用。**

**下载**：[GitHub Releases](https://github.com/lxsp203/shoushi/releases) ｜ [Gitee 发行版](https://gitee.com/lxxxxxxxp/shoushi/releases)
**源码**：[GitHub](https://github.com/lxsp203/shoushi) · [Gitee](https://gitee.com/lxxxxxxxp/shoushi)

> **这个 mod 自己不执行任何原版动作。**
> 手势要干什么，完全由订阅 `GestureEvent` 的附属 mod 决定。

```
        ┌──────────┐  21 个关键点  ┌────────────┐  手势名   ┌──────────────┐
  📷 ──▶│ MediaPipe│ ────────────▶ │ 手势分类器  │ ──TCP──▶ │  shoushi     │
        │ Python   │               │ 规则 + 投票 │  NDJSON  │ (只发事件)    │
        └──────────┘               └────────────┘          └──────┬───────┘
                                                                  │ GestureEvent
                                                                  ▼
                                                          ┌──────────────┐
                                                          │  附属 mod     │
                                                          └──────────────┘
```

---

## 〇、下载与前置

| 要装的东西 | 大小 | 说明 |
|---|---|---|
| `shoushi-1.4.0-standalone.jar`（内置 Python 运行时，Windows x64） | 85.6 MB | 开箱即用，和下一行**二选一** |
| `shoushi-1.4.0.jar`（精简版，需自备 Python） | 36 KB | macOS / Linux 只能走这个 |
| `shoushi-jujutsu-1.4.0.jar`（附属示例：苍 / 赫 / 无量空处 / 茈） | 15 KB | 可选 |
| 《咒术映界》`jujutsuvfx` ≥ 0.100.0 | — | 用附属才需要，见[原视频](https://www.bilibili.com/video/BV11cY763E34) |

前三个在 **[GitHub Releases](https://github.com/lxsp203/shoushi/releases)** /
**[Gitee 发行版](https://gitee.com/lxxxxxxxp/shoushi/releases)** 下载 —— 仓库本身不存二进制。
最后一个不附带、不转发：请到原视频 [BV11cY763E34](https://www.bilibili.com/video/BV11cY763E34)
简介里的网盘链接获取（作者：B站 UP 主 **速溶御坂**）。

> 本体目前仍是**预览版**（作者在原视频简介里写明"模组暂未完善"），道具注册名或行为
> 可能随版本变动。附属找不到道具时只会提示一句「快捷栏里没有……」，不会崩。

> **《咒术映界 · Jujutsu Realms》（`jujutsuvfx`）非官方附属声明**
>
> 本体作者：**速溶御坂**（B站），协议 `All Rights Reserved`。
> `shoushi-jujutsu` 是它的**非官方附属**，需搭配本体使用。它不包含、不修改、
> 不重新分发本体的任何代码与资源，只在运行时按注册名调用本体已注册的道具；
> 本体一切版权归原作者所有，本项目与作者无隶属关系，也未获官方背书。
>
> Unofficial add-on for *Jujutsu Realms* (`jujutsuvfx`, by 速溶御坂 on Bilibili,
> All Rights Reserved). The base mod is required and is **not** bundled, modified
> or redistributed here.

> ⚠️ 附属会自动切换快捷栏并按住右键，属于自动化输入。**部分服务器禁止宏**，
> 请自行确认并遵守服务器规则。这个 mod 不给任何道具、不绕过任何冷却。

本仓库源码使用 [MIT](LICENSE)；`standalone` jar 里打包的 Python / MediaPipe / OpenCV /
NumPy 等第三方组件各自的许可证见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。

---

## 一、快速开始

把 `shoushi-1.4.0-standalone.jar`（85.6 MB）丢进 `mods` 目录，
再配 `shoushi-jujutsu-1.4.0.jar` 和 jujutsuvfx，用 Forge 1.20.1 启动。

第一次启动会把内置的 Python 环境解压到 `<游戏目录>\shoushi\runtime\`（约 190 MB，
几秒钟，后台线程，不卡游戏）。

左上角会出现：

```
手势  张开手掌
Python 已连接
```

- **`【` 开/关手势识别**
- **`】` 开/关「手控视角」**（默认关，见第六节）
- **`、` 开/关摄像头预览窗口** —— 关掉窗口只是不显示画面，识别照常跑

三个键都能在「按键设置 → 手势识别」里改。Minecraft 里显示为 `[` `]` `\`；
中文输入法下这三颗键就是 **【** **】** **、**。

> 单独装这个 mod 不会产生任何游戏效果 —— 它只负责认手势。要真的做事，
> 需要配一个附属 mod，见第七节。

---

## 二、为什么是"内置 Python"

MediaPipe 官方没有桌面 JVM 版本：它的 Java 版只以 Android AAR 形式存在，
依赖 `android.graphics.Bitmap` 之类，桌面 JVM 加载不了。

所以这里把 `python-3.11-embed` + `mediapipe` + `opencv` 打进 jar，
首次启动解压出来后作为子进程运行，通过本地 TCP 把手势名发回来。
识别质量和官方完全一致，代价只是 85 MB 体积和一次解压。

为了压体积：把 mediapipe 里 `import matplotlib`（只为画图）改成可选导入（-60 MB）。
补丁由 `tools/build_runtime.py` 自动打。

---

## 三、手势

| 手势 | 英文键 | 判据 |
|---|---|---|
| ✊ 握拳 | `FIST` | 四指全蜷 |
| 🖐 张开手掌 | `OPEN_PALM` | 四指全伸 **+ 拇指张开** |
| ✌️ 剪刀手 | `VICTORY` | 食指 + 中指 |
| 3️⃣ 三根手指 | `THREE` | 食指 + 中指 + 无名指 |
| 🤟 摇滚（食指+小指） | `ROCK` | 食指 + 小指 |
| ☝️ 只伸食指 | `POINT` | 只伸食指 |
| 👍 竖大拇指 | `THUMB_UP` | 只伸拇指 |
| 🤏 捏合 | `PINCH` | 拇指食指捏在一起，其余三指蜷起 |
| 🕳️ 无量空处 | `VOID` | 食指与中指**并拢/交叉**，其余三指蜷起 |
| 🟣 虚式·茈 | `PURPLE` | 食指+中指**伸直并拢**，拇指贴住/捏住，无名/小指伸直（手背朝镜头也认） |
| 无 | `NONE` | 以上都不像 |

**这些只是"信号"，本身不带任何动作。** 手势图见 [`pics/gesture_open_palm.png`](pics/gesture_open_palm.png)，
生成脚本 [`tools/render_gesture.py`](tools/render_gesture.py)。

> 接上 [`addon-jujutsu`](addon-jujutsu/README.md) 之后：`OPEN_PALM` = 苍，
> `POINT` = 赫，`VOID` = 无量空处，`PURPLE` = 虚式·茈。手型参考视频（[BV1iULw6GEVd](https://www.bilibili.com/video/BV1iULw6GEVd/)）：
> 赫是**只伸食指**（约 196.8s），无量是**食指+中指**并拢（约 541.8s），苍是**张开手掌**；
> 茈是**食指+中指伸直并拢、拇指贴住/捏住，无名指+小指伸直**（[BV1Kw4m1C7hZ](https://www.bilibili.com/video/BV1Kw4m1C7hZ/)）；旧版“压进掌心”的 A/B 规则也还保留。

### 为什么张掌一定要带拇指

手搭在鼠标上时，四指是顺着鼠标伸直的、拇指贴在侧面 —— 和真张掌的四指角度几乎
一模一样。v1.0.0 只看四指，于是"用鼠标的那只手"会被认成张掌，直接把苍放出去。

加上拇指判据后两者能拉开 3 倍差距（合成手实测：真张掌 `spread=0.61`，鼠标手 `0.20`，
阈值 `0.45`）。可复现的用例在 [`python/test_gestures.py`](python/test_gestures.py)
里的「鼠标手」一条。

### 手背也不算手势

还有一个几何上完全无解的情况：**手背摊开五根手指**。四指角度、拇指张开度都和真张掌
一模一样，只靠 2D 关键点是区分不了的。

唯一能用的信息是掌心朝哪边：用 腕 / 食指根 / 小指根 三点张成掌心平面，法线的 z 分量
就是朝向。左右手是镜像，所以符号要按 MediaPipe 给的 Left/Right 翻一下
（`--palm-sign auto` 自动处理，也可以用 `positive` / `negative` 手动指定）。

真实数据上分得很干净：掌心朝镜头时 facing 中位数 **+0.69**，手背朝镜头那一批落在
**-0.28 ~ -0.46**，默认门槛 `--palm-min 0.20`。同一段录像里 47 帧"张掌"有 10 帧其实是
手背，全部被这条挡掉。

### 无量空处 = 食指 + 中指并拢

原作里这个印是**单手**的：食指竖起、中指缠绕上去，其余三指蜷起（源头是帝釈天印）。
对摄像头来说"缠绕"这个细节看不出来，所以判据取它的几何本质：

| | 食指+中指 | 两指夹角 | 无名指/小指 |
|---|---|---|---|
| `VOID` 无量空处 | 都伸直 | **并拢/交叉，≤ 12°** | 蜷起 |
| `VICTORY` 剪刀手 | 都伸直 | 张开，> 12° | 蜷起 |

两者的手指伸直状态完全一样，**唯一的区别就是两指的夹角**，所以 `VOID` 必须排在
`VICTORY` 前面判定。阈值 `--void-spread` 可调。

> 别真的让中指压到食指上 —— MediaPipe 会把中指看成"弯了"，反而认成 `POINT`。
> 两根手指**并拢竖直**就够，视觉上和原作的印很接近。
>
> **现在 `POINT` 接着赫**（附属里），所以中指一弯就会从"领域"变成"赫"：
> 想放无量空处，食指和中指都要伸直、并拢竖直。

### 虚式·茈 = 食指中指伸直并拢、拇指捏住

2026-12-10 的实机数据（`.wdnk`，juju 0.113.14）里，自然手型是**视频版**：

| | 食指 a1 | 中指 a2 | 无名 a3 | 小指 a4 | 拇指 | 判读 |
|---|---|---|---|---|---|---|
| 视频版（现在） | 139~165 | 138~165 | 伸直 | 伸直 | `pinch 0.1~0.7`、`thumb_spread 1.3~2.2` | `PURPLE` |
| A 压进掌心（旧） | 3~94 | 3~74 | 136~173 | 163~178 | 压在指上 | 仍收（第二手型） |
| B 向前半弯 | 96~119 | 81~110 | 135~168 | 159~176 | — | 不收 |

视频版判据：`a1/a2 > 130`、食指-中指夹角 `v ≤ 12`、`pinch ≤ 0.8`、
`thumb_spread ≥ 1.0`、无名/小指 `a3/a4 > 120` 且 `curl > 0.8/0.75`。
这段规则放在**掌心门之前**，所以手背朝镜头（`facing ≈ -0.25`）也认。

旧的“压进掌心”A/B 规则还保留：`a1<110、a2<90`，`a3/a4>120`，`a3-a2>55`、`a4-a2>55`。
它和视频版是同一个 `PURPLE` 的两种手型，谁先命中用谁。

> 识别后附属会自动蓄力 33 tick、释放、等 122 tick 动画播完再切回；STOP 不打断。

### 每根手指到底看什么

不是只看"伸直/蜷起"一个布尔值。每根手指有三个独立的量：

| 量 | 含义 | 伸直 | 蜷起 |
|---|---|---|---|
| PIP 关节角 | ∠(指根, 近端指节, 指尖) | ≈170° | ≈90~130° |
| 弦长比 `curl` | 指根→指尖的直线 ÷ 三节折线长 | ≈0.98 | ≈0.70~0.85 |
| 指尖朝向 `align` | 指尖方向与掌轴的余弦 | ≈+0.9 | ≈0~-0.6 |

"伸直"要求**关节角**和**弦长比**同时成立 —— 这能挡住"PIP 角度很大、但手指实际
弯在别的关节"的姿势（单看角度会被骗过去）。整体还有几个量：掌心法线朝向、
五指张开度 `span`、掌宽/掌长、食指-中指夹角、中指-无名指…的指向差。

**但只有量过才知道哪些可信。** 用真实录像做了分布统计后：

- `curl` 在"伸直"方向很干净（伸直中位 0.98，蜷起 0.70~0.85）→ **只加在"伸直"判定里**
- `curl` 在"蜷起"方向不可靠（0.85 和 0.98 挨太近）→ 不参与
- `align` 在 2D 投影上区分度不够（张掌的小指只有 +0.35，握拳的中指 +0.10）
  → **只做显示，不参与判定**
- `span` 也不够（握拳 1.70 vs 张掌 2.40，重叠）→ 同上
- DIP / MCP 关节角更差（蜷起时 DIP 中位仍有 160°）→ 不用

所以这套判据是"量过再选"，不是把所有能算的都堆进去。

### 特征层平滑

`--smooth-frames 3`（默认）：在**分类之前**把最近 3 帧的特征逐项取中位数。

用中位数而不是平均，是因为中位数对单帧离群值完全免疫。效果在真实录像上实测：
手势标签的切换次数从 **56 次降到 37 次**（降 34%），而识别到的张掌帧数几乎不变
（37 → 35）。想更稳可以调到 5，但会更迟钝；设 1 就是关掉。

---

## 四、配置

`config/shoushi-client.toml`

```toml
[general]
    enabled = true          # 进游戏时是否默认开启
    showHud = true          # 左上角指示器
    embeddedRuntime = true  # 用 jar 里内置的 Python；false 则只连外部服务
    preview = true          # 摄像头预览窗口
    port = 8765
    stableMs = 200          # 手势要保持多久才算数（毫秒）
    staleMs = 1200          # 多久收不到数据就认为断流，补发 STOP
    cooldownMs = 400        # 手势结束后，同一个手势多久内不再触发
    window = 8              # 投票窗口帧数
    votes = 6               # 窗口内要几帧一致才确认
    minConfidence = 0.6     # votes / window 低于它直接丢
    minMargin = 0.35        # 姿势离阈值太近（裕度不足）也丢

[viewSteer]
    enabled = false         # 手控视角，】键随时可切
    requireGesture = true   # 只在按着某个手势时才转视角
    yawSpeed = 9.0          # 满偏时每 tick 转多少度（20 tick = 1 秒 → 180°/s）
    pitchSpeed = 6.0
    range = 0.22            # 手相对中位偏出画面宽度的多少算满偏
    capWhileHolding = true  # 按住手势时自动降速，别让苍被甩在后面
    holdTurnSpeed = 2.0     # 按住手势时的合计转速上限（°/tick），苍的极限是 2.2
    deadZone = 0.15         # 中位附近多大范围内手不动
    smooth = 0.35           # 平滑系数（越小越稳、越迟钝）
    invertX = false
    invertY = false
```

大部分键保存后会自动重载，不用重启游戏。例外（要重启游戏才生效）：

- `port` —— 连接线程只在启动时建一次；
- `window` / `votes` —— 启动 Python 时作为命令行参数传过去；
- `embeddedRuntime` —— 只在启动流程里读一次。

> 从 1.0.0 升上来的老配置不会自动改：`stableMs` / `minConfidence` 还是旧值，
> 新键会以默认值追加。想用新默认值就把 `general` 段删掉让它重建。

---

## 五、调参

现在有四层过滤，从粗到细：

0. **掌心朝向**（`--require-palm` / `--palm-sign` / `--palm-min`）
   摊开的手必须掌心朝镜头。手背五根手指的几何和真张掌完全一样，这是唯一的区分手段。
   握拳、捏合这类"蜷起来"的姿势法线不可靠，不参与这道判定。
1. **选手机制**（`--num-hands` / `--hand-policy` / `--zone-bottom` / `--min-palm`）
   画面里同时出现两只手时（比如一只手在鼠标上），先按"手腕高度 + 手掌大小"挑一只，
   而不是让 MediaPipe 按置信度随便选。默认挑**手腕位置最靠上**的那只。
2. **Python 投票**（`--window` / `--votes`）
   默认 8 帧里至少 6 帧一致，`votes / window = 0.75` —— 这就是 `minConfidence` 比较的对象。
3. **裕度 `minMargin`**（只在**进入**时卡）
   每条规则会报告"离它的阈值有多远"（0 = 正好压在阈值上，1 = 很稳），
   一个手势的裕度取它所有判据里的最小值。**这是最有效的一道**：
   "差一点点的张掌"会被挡在这里，而不是靠硬阈值。
   一旦 START，按住期间不再因为裕度抖动而松开；松开由标签变化/断流决定。
4. **`stableMs` + `cooldownMs`**
   确认之后还要稳定保持 `stableMs` 才发 START；手势结束后 `cooldownMs` 内不再接
   同一个手势，所以手抖一下不会连发两次。

手感建议：手离镜头 **0.5–1 米**，手掌占画面 1/3，正面光，别逆光。

### 用真机数据调阈值

凭肉眼改数字是猜。先录：

```bat
python\run_server.bat --record hands.jsonl
```

它会每帧把画面里每只手的关键点、被选中的是哪只、分类结果和裕度写进 JSONL。
"鼠标手"和"真张掌"各录 30 秒，然后：

```bat
python tools\replay_hands.py hands.jsonl
```

按段看每种姿势被分成了什么、裕度多少、有多少帧被 `minMargin` 挡掉，再决定是改
`--thumb-spread` 还是打开 `--fan-angle`。

所有阈值都能在命令行改，不用重新打包：

```bat
python gesture_server.py --thumb-spread 0.50 --fan-angle 12 --hand-policy largest
python gesture_server.py --no-require-thumb     :: 复现旧行为，用来对比
```

---

## 六、手控视角（】键）

这一节解释为什么值得开。

《咒术映界》的「苍」是**跟着视角走**的：服务端每 tick 把球的位置算成
`眼睛 + 视线方向 × reach`，`reach` 每 tick 长 0.15（上限 12 格），而视线方向
**每 tick 最多转 2.2°**。也就是说：

- 苍的扫动完全由你的视角决定；
- 视角甩得比 44°/s 快，苍就会落后、拖出一条弧线 —— 这就是它的"动态"来源。

问题是：手势只能按住右键，动不了视角。想让苍跟着手扫，就得有人把"手"翻译成"视角"。

开了 】 之后：

1. Python 每帧把掌心在画面里的坐标一起发过来（30 Hz，几十字节）；
2. Java 端把"偏离画面中心多少"映射成每 tick 的 yaw / pitch 增量：
   手往右 → 视角往右，手往下 → 视角往下（`invertY` 可反）；
3. 画面中央有一圈死区（`deadZone`），手停在那儿视角就不动；
4. 偏移量做指数平滑（`smooth`），摄像头抖动不会变成画面抖动。

于是：**举着张掌、把手往左一带，苍就跟着往左扫出去。** 手放下，苍定点。

### 为什么按住手势时会自动限速

「苍」的视线轴每 tick **最多转 2.2°**（约 44°/s），这是 jujutsuvfx 里
`BlueGuidance.turn()` 写死的常数 —— 它的配置项里只有光照/闪光/音乐/破坏/
伤害百分比/领域时长，**没有苍的转速**。视角转得比 2.2°/tick 快，球就会落在后面、
离开准星。

所以 `capWhileHolding = true` 时：**按着手势期间**，yaw 和 pitch **合起来的**角速度
被压到 `holdTurnSpeed`（默认 2.0，留一点余量）。放开手势之后又是 180°/s 的快转。

- 想让球贴得更紧：`2.0` 或更低
- 想扫得更快、接受球拖在后面：`2.6` 以上（球开始跟不上了）
- 完全不要这个限制：`capWhileHolding = false`

细节：

- 默认 `requireGesture = true`，只在按着某个手势时才转视角 —— 不然你正常玩的时候
  手一进画面视角就跑。
- 只改了 yaw / pitch，没有触碰玩家移动；和鼠标是叠加关系，不会打架。
- 外部模式（自己开 `run_server.bat`）要加 `--view-steer` 参数，否则 Python 不会发坐标。

---

## 七、写一个附属 mod

`shoushi` 对外只暴露一个东西：`com.shoushi.gesture.api.GestureEvent`，
发在 `MinecraftForge.EVENT_BUS` 上。

```java
@Mod.EventBusSubscriber(modid = "your_mod", value = Dist.CLIENT, bus = Bus.FORGE)
public final class MyHandler {

    @SubscribeEvent
    public static void onGesture(GestureEvent event) {
        if (event.getGesture() != Gesture.OPEN_PALM) return;

        if (event.getStage() == GestureEvent.Phase.START) {
            // 手势被确认：开始做事（按住、放技能……）
            event.setHandled();
        } else {
            // 手势结束：收尾、松手
        }
    }
}
```

关键点：

- **START / STOP 一定成对**。换成别的手势、打开 GUI、关掉开关、Python 断流，
  都会补发 STOP。所以"按住"类技能可以直接 START 按下、STOP 松开。
- `setHandled()` 只是给多个附属 mod 之间做优先级协商用的（谁先接住算谁的），
  shoushi 自己不会再做任何动作。
- 依赖方式：`mods.toml` 里把 `shoushi` 写成 `mandatory=true`、`ordering="AFTER"`；
  编译期拿 `shoushi-1.4.0.jar`（36 KB 那个）当 `compileOnly` 就行。

现成的例子见 [`addon-jujutsu`](addon-jujutsu/README.md)：

- 「张开手掌」→《咒术映界》的「术式顺转·苍」（`jujutsuvfx:blue`，按住）
- 「只伸食指」→「术式反转·赫」（`jujutsuvfx:red`，按住）
- 「无量空处」→「领域展开·无量空处」（`jujutsuvfx:unlimited_void`，点一下）
- 「虚式·茈」→「虚式·茈」（`jujutsuvfx:purple`，识别即释放，动画播完再切回）

它们都会：出手前检查你有没有在吃/喝东西（不抢）、在快捷栏找道具并切过去、
苍/赫 START 按住右键、STOP 松开并把快捷栏切回原来那格；茈特殊：START 蓄力 33 tick 自动松开，STOP 不打断，122 tick 动画播完再切回。

---

## 八、常见问题

**HUD 一直"Python 未连接"**
看 `<游戏目录>\shoushi\gesture-server.log`。第一次启动还在解压的话，等几秒。

**`module 'mediapipe' has no attribute 'solutions'`**
新版 mediapipe 删了旧的 `solutions` API，本项目用的是新的 Tasks API。

**手势识别到了，但游戏里没反应**
正常 —— 你没装附属 mod，或者在附属那边没绑这个手势。

**张掌不触发（1.1.0 之后）**
现在张掌要求拇指也张开。嫌太严就自己开 `run_server.bat --no-require-thumb`
对比一下；或者调低 `--thumb-spread`。

**误触还是多**
按第五节四层往上加，先看 `--record` 录下来的数据，别盲调。
另外确认 `--num-hands 2` 生效 —— 预览窗口里 `hands` 显示画面中有几只。

---

## 九、目录结构

```
shoushi\
├─ mod\                      Forge 1.20.1 工程（手势基座）
│  └─ src\main\java\com\shoushi\gesture\
│     ├─ Gesture.java            手势枚举
│     ├─ Config.java             配置
│     ├─ api\GestureEvent.java   ★ 对外唯一接口
│     ├─ runtime\PythonRuntime.java  解压内置环境 + 起进程
│     └─ client\
│        ├─ GestureClient.java       TCP 客户端
│        ├─ GestureController.java   门槛 → 去抖 → 冷却 → 发事件
│        ├─ ViewSteering.java        手控视角
│        ├─ GestureHud.java          左上角指示器
│        ├─ GestureService.java      单 jar 启动流程
│        └─ Client{Setup,GameEvents}.java
├─ addon-jujutsu\            附属 mod 示例
├─ python\                   手动 / 调试用的独立环境（带预览窗口）
├─ tools\
│  ├─ build_runtime.py       组装内置运行时 → mod/runtime-dist/runtime.zip
│  ├─ replay_hands.py        离线回放录下来的手部数据
│  ├─ render_gesture.py      渲染手势卡
│  ├─ launch_client.ps1      绕过启动器直接拉客户端（测试用）
│  └─ LAUNCH.md              ★ 本机测试怎么把游戏拉起来（开发调代码看这里）
├─ pics\                     手势图 / 视频抽帧
├─ LICENSE                   本项目源码的 MIT 许可证
├─ THIRD-PARTY-NOTICES.md    standalone jar 里各第三方组件的许可证
└─ TEST-NOTES.md             实机测试记录（开发用）
```

---

## 十、构建

需要 **JDK 17**，以及能跑 `pip` 的 Python（打包运行时用）。

```bat
python tools\build_runtime.py           :: 生成 runtime.zip（约 86 MB）
cd mod
gradlew build                           :: -> shoushi-1.4.0.jar            (36 KB，需外部 Python)
gradlew standaloneJar                   :: -> shoushi-1.4.0-standalone.jar (85.6 MB，开箱即用)

cd ..\addon-jujutsu
gradle build                            :: 附属没有 wrapper，用系统 gradle（会先自动同步 shoushi 的 jar）
```

> 改了 `gestures.py` / `gesture_server.py` 之后：**外部模式**重启 `run_server.bat`
> 就生效；**内置模式**必须重跑第一步再打 `standaloneJar`，并且把
> `PythonRuntime.RUNTIME_VERSION` +1 —— 否则老用户不会重新解压，改了等于没改。

---

## 十一、手动模式（有预览窗口）

单 jar 模式也会弹预览窗口（`preview = true`）。想边比划边看骨架：

```bat
python\run_server.bat
```

窗口里会显示识别结果、裕度、帧率、画面里有几只手，以及底部那行
`thumb/index/middle/ring/pinky=01111 pinch=0.86 spread=0.20 reach=1.72 fan=0`
判据数值 —— 调阈值时很有用。

这时候把配置里的 `embeddedRuntime` 设成 `false`，mod 就只连外部服务，不会自己去解压。

---

## 十二、本机测试（开发用）

改完代码想进游戏看效果，按 [`tools/LAUNCH.md`](tools/LAUNCH.md) 走：编 jar → 塞进
测试实例的 `mods` → 先起外部 Python → 再用 `tools\launch_client.ps1` 拉客户端。

那份文档里有完整的命令、日志位置、排障对照表，以及"改了什么要重启什么"的对照。
