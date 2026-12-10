# 第三方组件与许可证说明 / Third-party notices

本仓库的**源码**（`shoushi` 手势基座 + `shoushi-jujutsu` 附属）使用 [MIT](LICENSE)。

但 **`shoushi-<version>-standalone.jar` 这个 85 MB 的发布件里打包了第三方二进制**，
它们各自保留自己的许可证。这份文件列出全部组件、版本、许可证和完整许可证文本的位置。

> The source code of this repository is MIT licensed. The **standalone jar**,
> however, bundles third-party binaries (a CPython runtime plus the Python
> packages listed below). Those keep their own licenses. Full license texts
> ship inside the jar and are extracted to `<game>/shoushi/runtime/` on first
> launch.

---

## 一、standalone jar 里到底打包了什么

`shoushi-*-standalone.jar` 内的 `shoushi-runtime.zip` 解压后是：

| 组件 | 版本 | 许可证 | 版权 |
|---|---|---|---|
| CPython（embeddable 运行时） | 3.11.9 | [PSF License v2](https://docs.python.org/3/license.html) | © Python Software Foundation |
| MediaPipe | 0.10.35 | [Apache-2.0](https://github.com/google-ai-edge/mediapipe/blob/master/LICENSE) | © Google LLC |
| OpenCV（`opencv-python`） | 5.1.0.95 | Apache-2.0（另含第三方组件） | © OpenCV team / Intel |
| NumPy | 2.4.6 | BSD-3-Clause（另含打包的第三方） | © NumPy Developers |
| absl-py | 2.5.1 | Apache-2.0 | © Google LLC |
| flatbuffers | 25.12.19 | Apache-2.0 | © Google LLC |
| sounddevice | 0.5.6 | MIT | © Matthias Geier |
| cffi | 2.1.1 | MIT | © Armin Rigo / PyPy team |
| pycparser | 3.12 | BSD-3-Clause | © Eli Bendersky |
| certifi | 2026.11.20 | MPL-2.0 | © Kenneth Reitz |
| packaging | 26.4 | Apache-2.0 / BSD | © Donald Stufft 等 |
| python-dateutil | 4.0.0 | Apache-2.0 / BSD | © Gustavo Niemeyer |
| tzdata | 2026.6 | Apache-2.0（数据本身为公有领域） | IANA / Paul Eggert |
| `hand_landmarker.task` | float16/1 | MediaPipe 官方发布的模型文件，随 MediaPipe 一同分发 | © Google LLC |

**没有**打包：matplotlib / Pillow / fontTools / pip / setuptools（`tools/build_runtime.py`
会把它们裁掉以减小体积）。site-packages 里残留的 `contourpy` / `cycler` /
`kiwisolver` / `pyparsing` 的 `dist-info` 只是元数据，对应代码已被删除。

---

## 二、许可证全文在哪

首次启动解压到 `<游戏目录>/shoushi/runtime/` 之后，可以直接读到：

```
runtime/
├─ LICENSE.txt                                  ← CPython / PSF
├─ Lib/site-packages/
│  ├─ mediapipe-0.10.35.dist-info/licenses/LICENSE      ← Apache-2.0
│  ├─ numpy-2.4.6.dist-info/licenses/                   ← BSD-3 + 子组件
│  ├─ absl_py-2.5.1.dist-info/…                         
│  ├─ flatbuffers-25.12.19.dist-info/…
│  ├─ sounddevice-0.5.6.dist-info/…
│  ├─ certifi-2026.11.20.dist-info/…
│  └─ cv2/LICENSE.txt, cv2/LICENSE-3RD-PARTY.txt        ← OpenCV
```

不装游戏也可以直接看：`jar tf shoushi-*-standalone.jar` → 取 `shoushi-runtime.zip` →
里面的同一批路径。

---

## 三、对 MediaPipe 的一处修改（Apache-2.0 §4(b)）

`tools/build_runtime.py` 会改 `mediapipe/tasks/python/vision/drawing_utils.py` 的**一行**：
把模块级的 `import matplotlib.pyplot as plt` 包成可选导入（`try/except ImportError`，
失败时 `plt = None`），这样就能把 matplotlib 整套删掉、省约 60 MB。

- 修改处**在原文件里带注释标注**（`# shoushi: matplotlib 仅用于可视化，运行时不需要`），
  满足 Apache-2.0 §4(b) "modified files must carry prominent notices" 的要求；
- 修改只影响预览绘制工具，**不改动识别逻辑**，也不改变模型；
- 除这一行外，其余第三方文件均未修改。

---

## 四、不包含《咒术映界 / Jujutsu Realms》

`shoushi-jujutsu` 是《咒术映界》（mod id `jujutsuvfx`）的**非官方附属**。

- 本体作者：B站 UP 主 **速溶御坂**，原视频
  [BV11cY763E34](https://www.bilibili.com/video/BV11cY763E34)（模组通过该视频简介里的网盘分发）；
- 本体 jar 内 `mods.toml` 的 `license` 字段为 `All Rights Reserved`；
- 该 jar 的 `authors` 字段写的是 `VFX Workshop`（工作室/团队名），
  **B站发布账号是「速溶御坂」**，两者指同一份作品的不同署名，请不要把 `VFX Workshop`
  或视频标题里的「老吴」当成作者个人名。

具体来说：

- 本仓库与发布件**不包含、不修改、不重新分发**它的任何代码、纹理、模型或配置文件；
- 附属只在运行时按注册名（`jujutsuvfx:blue` / `red` / `unlimited_void` / `purple`）
  调用本体已经注册好的道具，等价于玩家自己按住右键；
- 本体的全部权利归其作者所有，本项目与作者无隶属关系，也未获得其官方背书。

需要本体请到原视频 [BV11cY763E34](https://www.bilibili.com/video/BV11cY763E34) 简介里的
网盘链接获取。缺了本体，附属仍能正常加载，只是不会释放任何技能。

---

## 五、报告问题

如果你认为本仓库的某个文件侵犯了你的权利，请开一个 issue 说明文件路径与权利依据，
我会在核实后删除或替换。
