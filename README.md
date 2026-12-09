# Shoushi Gesture Control —— 用摄像头做手势，喂给别的 mod

把 MediaPipe Hands 识别出的手势，通过 Forge 事件交给附属 mod 去用。
**Forge 1.20.1 / 纯客户端 / 单 jar 开箱即用。**

> **这个 mod 自己不执行任何原版动作。**
> 早期那套"握拳挖掘、张掌放方块、竖拇指跳跃"已经删掉了 —— 手势要干什么，
> 完全由订阅 `GestureEvent` 的附属 mod 决定。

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

## 一、快速开始

把 `mod\build\libs\shoushi-1.0.0-standalone.jar`（约 70 MB）丢进 `mods` 目录，
用 Forge 1.20.1 启动。

第一次启动会把内置的 Python 环境解压到 `<游戏目录>\shoushi\runtime\`（约 190 MB，
几秒钟，后台线程，不卡游戏）。

左上角会出现：

```
手势  张开手掌
Python 已连接
```

**默认按 `G` 开/关手势识别**（"按键设置 → 手势识别"里可以改键）。

> 单独装这个 mod 不会产生任何游戏效果 —— 它只负责认手势。要真的做事，
> 需要配一个附属 mod，见第六节。

---

## 二、为什么是"内置 Python"

MediaPipe 官方没有桌面 JVM 版本：它的 Java 版只以 Android AAR 形式存在，
依赖 `android.graphics.Bitmap` 之类，桌面 JVM 加载不了。

所以这里把 `python-3.11-embed` + `mediapipe` + `opencv-headless` 打进 jar，
首次启动解压出来后作为子进程运行，通过本地 TCP 把手势名发回来。
识别质量和官方完全一致，代价只是 70 MB 体积和一次解压。

为了把体积压到 70 MB：用 headless OpenCV 替掉完整版（-65 MB），
并把 mediapipe 里 `import matplotlib`（只为画图）改成可选导入（-60 MB）。
补丁由 `tools/build_runtime.py` 自动打。

---

## 三、手势

| 手势 | 英文键 |
|---|---|
| ✊ 握拳 | `FIST` |
| 🖐 张开手掌 | `OPEN_PALM` |
| ✌️ 剪刀手 | `VICTORY` |
| 3️⃣ 三根手指 | `THREE` |
| 🤟 摇滚（食指+小指） | `ROCK` |
| ☝️ 只伸食指 | `POINT` |
| 👍 竖大拇指 | `THUMB_UP` |
| 🤏 捏合 | `PINCH` |
| 无 | `NONE` |

**这些只是"信号"，本身不带任何动作。** 手势图见 [`pics/gesture_open_palm.png`](pics/gesture_open_palm.png)，
生成脚本 [`tools/render_gesture.py`](tools/render_gesture.py)（用的是分类器同一份 21 点骨架）。

---

## 四、配置

`config/shoushi-client.toml`

```toml
[general]
    enabled = true          # 进游戏时是否默认开启
    showHud = true          # 左上角指示器
    embeddedRuntime = true  # 用 jar 里内置的 Python；false 则只连外部服务
    port = 8765
    stableMs = 120          # 手势要保持多久才算数（毫秒）
    staleMs = 1200          # 多久收不到数据就认为断流，补发 STOP
    minConfidence = 0.5
```

改完保存会自动重载，不用重启游戏。

---

## 五、调参

三层过滤：

1. **Python 端投票**：6 帧里至少 4 帧是同一个才认（`gesture_server.py` 的 `--window` / `--votes`）。
2. **`stableMs`**：同一个手势要稳定保持这么久才发 START。嫌灵敏就调到 `200~300`。
3. **`minConfidence`**：投票比例低于它的直接丢掉。

手感建议：手离镜头 **0.5–1 米**，手掌占画面 1/3，正面光，别逆光。

---

## 六、写一个附属 mod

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
  编译期拿 `shoushi-1.0.0.jar`（25 KB 那个）当 `compileOnly` 就行。

现成的例子见 [`addon-jujutsu`](addon-jujutsu/README.md)：把「张开手掌」接到
《咒术映界》的「术式顺转·苍」上。

---

## 七、常见问题

**HUD 一直"Python 未连接"**
看 `<游戏目录>\shoushi\gesture-server.log`。第一次启动还在解压的话，等几秒。

**`module 'mediapipe' has no attribute 'solutions'`**
新版 mediapipe 删了旧的 `solutions` API，本项目用的是新的 Tasks API。

**手势识别到了，但游戏里没反应**
正常 —— 你没装附属 mod，或者在附属那边没绑这个手势。

---

## 八、目录结构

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
│        ├─ GestureController.java   去抖 → 发事件
│        ├─ GestureHud.java          左上角指示器
│        ├─ GestureService.java      单 jar 启动流程
│        └─ Client{Setup,GameEvents}.java
├─ addon-jujutsu\            附属 mod 示例
├─ python\                   手动 / 调试用的独立环境（带预览窗口）
├─ tools\
│  ├─ build_runtime.py       组装内置运行时 → mod/runtime-dist/runtime.zip
│  ├─ render_gesture.py      渲染手势卡
│  └─ launch_client.ps1      绕过启动器直接拉客户端（测试用）
└─ pics\                     手势图 / 视频抽帧
```

---

## 九、构建

需要 **JDK 17**，以及能跑 `pip` 的 Python（打包运行时用）。

```bat
python tools\build_runtime.py           :: 生成 runtime.zip（约 70 MB）
cd mod
gradlew build                           :: -> shoushi-1.0.0.jar            (25 KB，需外部 Python)
gradlew standaloneJar                   :: -> shoushi-1.0.0-standalone.jar (70 MB，开箱即用)

cd ..\addon-jujutsu
gradlew build                           :: 附属（会先自动同步 shoushi 的 jar）
```

改了 `gestures.py` / `gesture_server.py` 之后要重跑第一步，否则 jar 里还是旧脚本。

---

## 十、手动模式（有预览窗口）

单 jar 模式用的是 headless OpenCV，**没有预览窗口**。想边比划边看骨架：

```bat
python\run_server.bat
```

窗口里会显示识别结果、帧率，以及底部那行 `thumb/index/middle/ring/pinky=01100`
判据数值 —— 调阈值时很有用。这时候把配置里的 `embeddedRuntime` 设成 `false`，
mod 就只连外部服务，不会自己去解压。
