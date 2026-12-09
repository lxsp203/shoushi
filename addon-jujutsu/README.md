# Shoushi x Jujutsu —— 附属 mod 示例

把 shoushi 认出的手势接到《咒术映界》（jujutsuvfx）的技能上。

| 手势 | 技能 | 道具 |
|---|---|---|
| 🖐 张开手掌 | 术式顺转·**苍** | `jujutsuvfx:blue` |
| 🕳️ 无量空处（食指+中指并拢） | 领域展开·**无量空处** | `jujutsuvfx:unlimited_void` |

这个 mod 自己不识别手势、也不做任何渲染：手势来自 shoushi，技能来自 jujutsuvfx
的现成道具。它只做一件事 —— 在中间把两者接起来，所以 jujutsuvfx 一行都不用改，
它在服务端看到的和玩家手按右键完全一样。

---

## 用

1. 游戏里 `/give @s jujutsuvfx:blue` 拿到苍，**放进快捷栏**
2. 摆出张开手掌（五指张开、拇指也张开 —— 1.1.0 之后张掌要求拇指）
3. 苍出现在面前并往前推；**手放下 = 松手定点**
4. 想让它扫出去：开着 shoushi 的「手控视角」（`H`），举着张掌把手往旁边带

快捷栏里没有苍的时候，它会提示一句然后把这次手势让回去，你不会被卡住。

---

## 手感是怎么来的

jujutsuvfx 的苍是**跟着视角走**的：服务端每 tick 算 `眼睛 + 视线方向 × reach`，
`reach` 每 tick 长 0.15（上限 12 格），视线方向每 tick 最多转 2.2°。

所以这个附属只做两件事，剩下全交给原版：

| 手势 | 我们做什么 | 原版接着做什么 |
|---|---|---|
| START | 切到苍、`keyUse.setDown(true)` | `startUsingItem` → juju 起手、苍开始延伸 |
| STOP | `keyUse.setDown(false)` | `releaseUsingItem` → juju `park()` → 苍定点 |

**不能直接调 `gameMode.useItem`**：原版只在 `keyUse` 松开时才触发 `releaseUsingItem`，
绕过去的话苍会一直挂着松不了手。

---

## 两处体贴（1.1.0 加的）

- **不抢**：出手前如果玩家本来就在用别的东西（吃东西、拉弓、喝药），
  这次手势直接放过去，不会打断。
- **切回原格**：STOP 时把快捷栏切回施法前那格（前提是玩家自己没换过格子）。
  万一误触，至少手上的东西不会被换走。

---

## 构建

```bat
cd ..\mod && gradlew build          :: 先有 shoushi-1.1.0.jar
cd ..\addon-jujutsu && gradlew build
```

`compileJava` 会先把 `../mod/build/libs/shoushi-<shoushi_version>.jar` 同步到
`libs/` 再编译，所以改了基座 API 之后直接编附属就行，不会对着旧 jar 编译。

`shoushi_version` 在 [`gradle.properties`](gradle.properties) 里，
和 `mods.toml` 里的 `[${shoushi_version},)` 是同一个数。

---

## 自己接别的技能

看 [`BlueCastHandler.java`](src/main/java/dev/shoushi/jujutsu/BlueCastHandler.java)，
换成别的注册名（比如 `jujutsuvfx:red`）和别的手势就行。注意三件事：

1. 一定要 `event.setHandled()`，否则多个附属会同时响应同一个手势；
2. START / STOP 成对处理 —— 这是 shoushi 的保证，按住类技能可以放心用；
3. 只做"模拟输入"（切栏、按右键），不要去猜 juju 的内部状态。
