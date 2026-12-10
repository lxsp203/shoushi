# Shoushi x Jujutsu —— 附属 mod 示例

把 shoushi 认出的手势接到《咒术映界》（jujutsuvfx）的技能上。

> **非官方附属声明**
>
> 本模组是《咒术映界 · Jujutsu Realms》（mod id `jujutsuvfx`，作者 **速溶御坂**（B站），
> `All Rights Reserved`）的**非官方附属**，需搭配本体使用。它不包含、不修改、不重新分发
> 本体的任何代码与资源，只在运行时按注册名调用本体已经注册好的道具；本体一切版权归
> 原作者所有，本项目与作者无隶属关系，也未获官方背书。本体请到原视频 [BV11cY763E34](https://www.bilibili.com/video/BV11cY763E34) 简介里的网盘获取。
>
> Unofficial add-on for *Jujutsu Realms* (`jujutsuvfx`, by 速溶御坂 (Bilibili), All Rights
> Reserved). Requires the base mod; the base mod is **not** bundled, modified or
> redistributed here. All rights remain with its author.
>
> ⚠️ 它会在触发时自动切换快捷栏并按住右键，属于自动化输入。**部分服务器禁止宏**，
> 请遵守服务器规则；本模组不给道具、不绕过冷却、不修改本体。

| 手势 | 技能 | 道具 |
|---|---|---|
| 🖐 张开手掌 | 术式顺转·**苍** | `jujutsuvfx:blue` |
| ☝️ 只伸食指 | 术式反转·**赫** | `jujutsuvfx:red` |
| 🕳️ 无量空处（食指+中指并拢） | 领域展开·**无量空处** | `jujutsuvfx:unlimited_void` |
| 🟣 虚式·茈（食指+中指伸直并拢、拇指捏住，无名/小指伸直） | 虚式·**茈** | `jujutsuvfx:purple` |

这个 mod 自己不识别手势、也不做任何渲染：手势来自 shoushi，技能来自 jujutsuvfx
的现成道具。它只做一件事 —— 在中间把两者接起来，所以 jujutsuvfx 一行都不用改，
它在服务端看到的和玩家手按右键完全一样。

---

## 用

1. 游戏里 `/give @s jujutsuvfx:blue` 拿到苍，**放进快捷栏**
2. 摆出张开手掌（五指张开、拇指也张开 —— 1.1.0 之后张掌要求拇指）
3. 苍出现在面前并往前推；**手放下 = 松手定点**
4. 想让它扫出去：开着 shoushi 的「手控视角」（`】`），举着张掌把手往旁边带
5. `/give @s jujutsuvfx:red` 拿到赫，放进快捷栏，**只伸食指**（其余三指蜷起）→ 按住放赫，食指收回 = 松手
6. `/give @s jujutsuvfx:unlimited_void` 拿到领域，食指+中指并拢竖起 → 领域展开
7. `/give @s jujutsuvfx:purple` 拿到茈，**食指+中指伸直并拢、拇指贴住/捏住，无名指+小指伸直**（手背朝镜头也认）→ 识别后自动蓄力 33 tick、释放、122 tick 动画播完再切回，手可以提前放下

快捷栏里没有对应道具的时候，它会提示一句然后把这次手势让回去，你不会被卡住。

---

## 手感是怎么来的

jujutsuvfx 的苍是**跟着视角走**的：服务端每 tick 算 `眼睛 + 视线方向 × reach`，
`reach` 每 tick 长 0.15（上限 12 格），视线方向每 tick 最多转 2.2°。

所以这个附属只做两件事，剩下全交给原版：

| 手势 | 我们做什么 | 原版接着做什么 |
|---|---|---|
| 苍 / 赫 START | 切到对应道具、`keyUse.setDown(true)` | `startUsingItem` → juju 起手、苍延伸 / 赫蓄力 |
| 苍 / 赫 STOP | `keyUse.setDown(false)` | `releaseUsingItem` → 苍 `park()` / 赫收手 |
| 茈 START | 切紫、按住、**33 tick 蓄力后自动松开** | `releasePurple` → 茈飞出去 |
| 茈 STOP | 不处理（动画播完再切回） | — |

> 赫先按「按住」实现（和苍一致）。如果实测 juju 的赫是一次性技能、按住会重复放，
> 把 `RedCastHandler` 改成 `VoidCastHandler` 那种「点一下、隔 3 tick 松手」就行。

无量空处是**按下就成立**的：`VoidCastHandler` 切道具 → 按下右键 → 隔 3 tick 松手，
不按住（领域在 `use()` 那一刻就开出来了，多按只会占着 `isUsingItem()`）。

**不能直接调 `gameMode.useItem`**：原版只在 `keyUse` 松开时才触发 `releaseUsingItem`，
绕过去的话苍会一直挂着松不了手。

> 赫的手型来自参考视频/原作：**只伸食指**、其余三指蜷起、拇指压在拳上
> （约 196.8s 红色那段）；无量的印是**食指+中指**并拢，苍是**张开手掌**。
> 所以赫直接用基座已有的 `POINT`，不需要新增手势。
>
> ⚠️ 无量空处一定要让食指和中指**都伸直**并拢；中指一弯就会被判成 `POINT`，
> 也就是会放成赫而不是领域。
>
> 茈和无量是**相反**的指型：茈 = 食指+中指**伸直并拢**、拇指贴住/捏住、**无名/小指伸直**；
> 无量 = 食指+中指伸直 + 无名指/小指蜷起。
> 2026-12-10 的实机手型是视频版；旧的“压进掌心”A/B 规则也还保留。

---

## 两处体贴（1.1.0 加的）

- **不抢**：出手前如果玩家本来就在用别的东西（吃东西、拉弓、喝药），
  这次手势直接放过去，不会打断。
- **切回原格**：STOP 时把快捷栏切回施法前那格（前提是玩家自己没换过格子）。
  万一误触，至少手上的东西不会被换走。

---

## 构建

```bat
cd ..\mod && gradlew build          :: 先有 shoushi-1.4.0.jar
cd ..\addon-jujutsu && gradle build :: 附属没有 wrapper，用系统 gradle
```

`compileJava` 会先把 `../mod/build/libs/shoushi-<shoushi_version>.jar` 同步到
`libs/` 再编译，所以改了基座 API 之后直接编附属就行，不会对着旧 jar 编译。

`shoushi_version` 在 [`gradle.properties`](gradle.properties) 里，
和 `mods.toml` 里的 `[${shoushi_version},)` 是同一个数。

---

## 自己接别的技能

看 [`BlueCastHandler.java`](src/main/java/dev/shoushi/jujutsu/BlueCastHandler.java) 或
[`RedCastHandler.java`](src/main/java/dev/shoushi/jujutsu/RedCastHandler.java)，
换成别的注册名（比如 `jujutsuvfx:purple`）和别的手势就行。注意三件事：

1. `event.setHandled()` **可选**，目前只是个标记 —— 基座不会因此把事件从别的附属那里收走，
   所以多个附属绑同一个手势时仍然会**同时**响应。真要互斥，得大家自觉检查 `isHandled()`
   并用 `EventPriority` 约定先后；
2. START / STOP 成对处理 —— 这是 shoushi 的保证，按住类技能可以放心用；
3. 只做"模拟输入"（切栏、按右键），不要去猜 juju 的内部状态。
