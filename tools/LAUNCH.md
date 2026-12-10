# 本机测试：怎么把 mod 拉起来

> 这份文档记的是**开发调试时**启动游戏的那套流程（绕过启动器、直连外部 Python），
> 不是给玩家看的安装说明 —— 玩家那份在 [`../README.md`](../README.md)。
>
> 平时改代码 → 看效果 → 改回去，走的就是这里面的第 3、4 步。

---

## 零、一句话总览

```
   ┌─ 1. 编 jar ──────────────┐
   │  gradle build           │
   └──────────┬──────────────┘
              ▼
   ┌─ 2. 塞进测试实例的 mods ──┐
   │  <版本目录>\mods\        │
   └──────────┬──────────────┘
              ▼
   ┌─ 3. 先起 Python 服务 ─────┐        ┌─ 4. 再起游戏 ────────────┐
   │  gesture_server.py       │◀──TCP──│  launch_client.ps1      │
   │  (摄像头 + 识别 + 预览)   │  8765  │  (Forge 客户端)          │
   └──────────────────────────┘        └──────────────────────────┘
              ▼                                    ▼
        看 gesture-server.log                 看 logs\latest.log
        「mod 已连接」                        「gesture client started」
```

顺序很重要：**先 Python 后游戏**。反过来的话客户端要重试几次才连上（2 秒一次，也能用，
只是会多等几秒）。

---

## 一、测试实例长什么样

本机用的是一份独立的 Forge 版本目录，游戏目录就是它自己（`--gameDir` 指向版本目录，
不是 `.minecraft`）：

```
D:\mcccccc\.minecraft\versions\shoushi-test\
├─ shoushi-test.json          ← 从 1.20.1-Forge_47.4.23 拷出来的版本描述
├─ shoushi-test.jar
├─ shoushi-test-natives\
├─ launch-args.txt            ← launch_client.ps1 每次启动时重写
├─ mods\                      ← ★ jar 放这里
│  ├─ shoushi-1.2.0.jar
│  ├─ shoushi-jujutsu-1.3.0.jar
│  └─ 【咒术老吴】jujutsu-vfx-0.102.5-forge-1.20.1.jar
├─ config\
│  └─ shoushi-client.toml     ← ★ embeddedRuntime 必须 false
└─ logs\latest.log
```

为什么不用 Gradle 的 `runClient`：`mod/gradle.properties` 里钉的是 Forge **47.2.0**，
而 jujutsuvfx 要求 **≥ 47.4.20**，dev 客户端根本加载不了它。这份实例是 47.4.23，正好。

---

## 二、编 jar

```powershell
$env:JAVA_HOME = 'D:\Program Files\Java\jdk-17'
cd D:\shoushi\mod
gradle build
cd D:\shoushi\addon-jujutsu
gradle build
```

产物：

- `mod\build\libs\shoushi-1.2.0.jar`（约 36 KB，**不含** Python 运行时，靠外部服务）
- `addon-jujutsu\build\libs\shoushi-jujutsu-1.3.0.jar`

> **坑**：Gradle 要写 `~\.gradle`（锁文件和缓存），如果命令跑在受限沙箱里会直接报
> `FileNotFoundException ... gradle-8.8-bin.zip.lck`。要么放开文件权限，要么确认
> `JAVA_HOME` 指向 JDK 17（不是 PATH 上那个 25）。

---

## 三、塞进 mods

```powershell
$mods = 'D:\mcccccc\.minecraft\versions\shoushi-test\mods'
Copy-Item D:\shoushi\mod\build\libs\shoushi-1.2.0.jar                  $mods -Force
Copy-Item D:\shoushi\addon-jujutsu\build\libs\shoushi-jujutsu-1.3.0.jar $mods -Force
Get-ChildItem $mods | Select-Object Name, Length
```

> **最重要的坑：同一个 `modId` 只能有一份 jar。** 版本升级时如果旧的没删，
> FML 会直接崩（duplicate mod）。所以改完版本号后先看一眼目录里是不是只剩一份。

---

## 四、配置成"外部 Python"

`<版本目录>\config\shoushi-client.toml` 里这一行必须是 false：

```toml
[general]
    embeddedRuntime = false
```

原因：不写 false 的话，mod 撑过 1.5 秒连不上就会去解压内置运行时（190 MB）并自己
拉起一个 Python —— 那是**发布形态**，调代码时不需要，而且我们想自己控制那个进程的
日志和参数。

（其实只要 Python 先起来，它会检测到已有连接而跳过解压；但显式关掉省得担心。）

其他值可以保持默认。调参时改这个文件是**热加载**的，不用重启游戏。

---

## 五、起 Python 服务

```powershell
$env:PYTHONIOENCODING = 'utf-8'      # 不加的话日志是 GBK，读出来全是乱码
$py  = 'D:\shoushi\python\.venv\Scripts\python.exe'
$out = 'D:\shoushi\build\gesture-server.out.log'
$err = 'D:\shoushi\build\gesture-server.err.log'

$p = Start-Process -FilePath $py `
    -ArgumentList '-u','gesture_server.py','--view-steer','--record','D:\shoushi\build\hands-palm.jsonl' `
    -WorkingDirectory 'D:\shoushi\python' `
    -RedirectStandardOutput $out -RedirectStandardError $err `
    -WindowStyle Hidden -PassThru

$p.Id          # 记一下 pid
```

参数含义：

| 参数 | 为什么加 |
|---|---|
| `-u` | **必须**。不加的话 stdout 被重定向时是块缓冲的，日志文件会一直空着，看不到 `[net] 已监听` |
| `--view-steer` | 每帧发掌心坐标，游戏里按 H 的手控视角才有数据 |
| `--record PATH` | 把手部关键点录成 JSONL，后面用 `tools\replay_hands.py` 离线调阈值 |
| `-WindowStyle Hidden` | 它本来就没有控制台窗口（输出被重定向了），实际能看到的是 OpenCV 那个预览窗口 |

起来之后日志里应该依次出现：

```
[net] 已监听 127.0.0.1:8765
[cam] 加载模型 hand_landmarker.task ...
[cam] 摄像头 0 已打开  640x480
[cam] 预览窗口 384x288（置顶），按 Q 只隐藏画面、识别继续跑
[net] 等待 mod 连接 127.0.0.1:8765 ...
[thr] Thresholds(...)              ← 当前生效的全部阈值，调参时先看这行
[rec] 手部关键点正在写入 ...
```

> **坑**：`--record` 是覆盖模式（`"w"`），**每次重启服务都会清空**。想留档先复制一份。

---

## 六、起游戏

```powershell
cd D:\shoushi
powershell -NoProfile -ExecutionPolicy Bypass -File tools\launch_client.ps1 `
    -VersionDir 'D:\mcccccc\.minecraft\versions\shoushi-test'
```

输出：

```
classpath: 94 entries
argfile  : ...\shoushi-test\launch-args.txt
launching...
started pid=29280
```

`launch_client.ps1` 干的事：读版本 JSON → 拼 classpath / JVM 参数 / 游戏参数 →
写成 `@argfile`（classpath 有 8 KB，超过 cmd 的 8191 上限，所以不能直接拼命令行）→
`Process.Start` 拉起来。

可选参数：

- `-DryRun`：只打印，不启动。**library 缺失时会先打印 `MISSING n libraries`**，值得先跑一次
- `-Foreground`：前台跑，能直接看控制台输出
- `-JavaExe`：默认是 `D:\idea\IntelliJ IDEA 2024.1.7\jbr\bin\java.exe`
- `-MinecraftDir`：默认从 `VersionDir` 往上两级推

---

## 七、确认连上了

两边各看一行就够。

**Python 侧**（注意日志文件被服务进程占着，普通 `Get-Content` 有时会报"被另一个
进程使用"，用共享句柄读）：

```powershell
$out = 'D:\shoushi\build\gesture-server.out.log'
$fs  = [IO.File]::Open($out, 'Open', 'Read', 'ReadWrite')
try { $sr = New-Object IO.StreamReader($fs, [Text.Encoding]::UTF8); $t = $sr.ReadToEnd() }
finally { $fs.Dispose() }
($t -split "`n") | Where-Object { $_ -match '已连接|预览' }
```

期望：`[net] mod 已连接 ('127.0.0.1', 56713) （当前 1 个客户端）`

**游戏侧**（同样是独占文件，要用共享方式读）：

```powershell
$log = 'D:\mcccccc\.minecraft\versions\shoushi-test\logs\latest.log'
$fs  = [IO.File]::Open($log, 'Open', 'Read', 'ReadWrite')
try { $sr = New-Object IO.StreamReader($fs, [Text.Encoding]::UTF8); $g = $sr.ReadToEnd() }
finally { $fs.Dispose() }
($g -split "`n") | Where-Object { $_ -match 'shoushi' }
```

期望：

```
[shoushi-jujutsu] loaded
[shoushi] loaded
[shoushi] 内置运行时已关闭，只连接外部 Python
[shoushi] gesture client started, port=8765 stableMs=200 ... minMargin=0.35
```

进世界之后 HUD 左上角出现「手势 xx / Python 已连接」就说明全链路通了。

---

## 八、"改一处东西要重启什么"

这是调代码时最常问的：

| 改了什么 | 要重启什么 |
|---|---|
| `gestures.py` / `gesture_server.py` | **只重启 Python**，游戏不用动（客户端每 2 秒重连） |
| Java 代码（mod 或附属） | 换 jar + **重启游戏**，Python 不用动 |
| 配置 `shoushi-client.toml` | 都不用，**热加载**，2 秒内生效 |
| `runtime.zip`（内置运行时） | 只有发布 standalone 时才需要；外部模式用不到 |

重启 Python：

```powershell
Get-Process python | Where-Object { $_.Path -like '*shoushi*' } | Stop-Process -Force
# 然后重新走第五步
```

重启游戏：

```powershell
Get-Process java, javaw | Where-Object { $_.MainWindowTitle -like '*Minecraft*' } | Stop-Process -Force
# 然后重新走第六步
```

---

## 九、排障对照表

| 现象 | 原因 / 处理 |
|---|---|
| `[net] 监听失败` | 8765 被占用。看 `Get-NetTCPConnection -LocalPort 8765`，把残留的 python 杀掉 |
| `[cam] 打不开摄像头 0` | 摄像头被别的程序占着（会议软件、另一份 gesture_server） |
| 日志文件一直是空的 | 启动时漏了 `-u` |
| 日志全是乱码 | 启动时没设 `PYTHONIOENCODING=utf-8`；或读取端没按 UTF-8 解 |
| 客户端一直重试 | Python 没起来 / 端口不对（`config` 里的 `port` 和 `--port` 要一致） |
| 启动即崩，提示 duplicate mod | `mods` 里同一个 modId 有多份 jar，删掉旧的 |
| 游戏里没有 HUD | 没进世界（HUD 只在有玩家时渲染），或者 `showHud = false` |
| 预览窗口不见了 | 按了 Q 或点了 ×（只是隐藏）。游戏里按 `J` 拉回来 |
| 手势全部无反应 | 先看 HUD 是不是「Python 未连接」；连上了就看预览窗口里手有没有入镜 |

---

## 十、收工

```powershell
# 关游戏
Get-Process java, javaw | Where-Object { $_.MainWindowTitle -like '*Minecraft*' } | Stop-Process -Force
# 关手势服务（只杀我们这一份，别误杀别的 python）
Get-Process python | Where-Object { $_.Path -like '*shoushi*' } | Stop-Process -Force
```

`--record` 录下来的文件在 `D:\shoushi\build\hands-palm.jsonl`（每帧一行 JSON），
可以直接喂给回放工具：

```powershell
python\.venv\Scripts\python.exe tools\replay_hands.py build\hands-palm.jsonl
python\.venv\Scripts\python.exe tools\replay_hands.py build\hands-palm.jsonl --min-margin 0.5
```

---

## 附：一整段拷走用

```powershell
# ---- 0. 编 ----
$env:JAVA_HOME = 'D:\Program Files\Java\jdk-17'
Push-Location D:\shoushi\mod;            gradle build --console=plain --no-daemon; Pop-Location
Push-Location D:\shoushi\addon-jujutsu;   gradle build --console=plain --no-daemon; Pop-Location

# ---- 1. 部署 ----
$gd   = 'D:\mcccccc\.minecraft\versions\shoushi-test'
$mods = Join-Path $gd 'mods'
Copy-Item D:\shoushi\mod\build\libs\shoushi-1.2.0.jar                  $mods -Force
Copy-Item D:\shoushi\addon-jujutsu\build\libs\shoushi-jujutsu-1.3.0.jar $mods -Force
Get-ChildItem $mods | Select-Object Name, Length      # 确认每个 modId 只有一份

# ---- 2. 起 Python ----
$env:PYTHONIOENCODING = 'utf-8'
Start-Process -FilePath 'D:\shoushi\python\.venv\Scripts\python.exe' `
    -ArgumentList '-u','gesture_server.py','--view-steer','--record','D:\shoushi\build\hands-palm.jsonl' `
    -WorkingDirectory 'D:\shoushi\python' `
    -RedirectStandardOutput 'D:\shoushi\build\gesture-server.out.log' `
    -RedirectStandardError  'D:\shoushi\build\gesture-server.err.log' `
    -WindowStyle Hidden
Start-Sleep -Seconds 15

# ---- 3. 起游戏 ----
powershell -NoProfile -ExecutionPolicy Bypass -File D:\shoushi\tools\launch_client.ps1 -VersionDir $gd
Start-Sleep -Seconds 55

# ---- 4. 确认 ----
$fs = [IO.File]::Open('D:\shoushi\build\gesture-server.out.log','Open','Read','ReadWrite')
try { $sr = New-Object IO.StreamReader($fs,[Text.Encoding]::UTF8); $t = $sr.ReadToEnd() } finally { $fs.Dispose() }
($t -split "`n") | Where-Object { $_ -match '已连接' } | Select-Object -Last 1
```
