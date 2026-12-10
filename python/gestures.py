"""
gestures.py -- 把 MediaPipe Hands 的 21 个手部关键点翻译成"手势名称"。

MediaPipe 关键点编号（单只手，归一化坐标，x/y 范围 0~1，y 轴向下）:

        8   12  16  20      <- 指尖 (TIP)
        7   11  15  19      <- 远端指节 (DIP)
        6   10  14  18      <- 近端指节 (PIP)
    4   5   9   13  17      <- 指根 (MCP) / 4 = 拇指指尖
    3                       <- 拇指指节 (IP)
    2                       <- 拇指 MCP
    1                       <- 拇指根
        0                   <- 腕 (WRIST)

判定思路（全部使用 2D 的 x/y，对旋转不敏感）:
  * 四指是否伸直：看 PIP 关节的夹角 ∠(MCP, PIP, TIP)，伸直≈180°，蜷起来会明显变小。
  * 拇指是否张开：除了看 IP 关节夹角，还要看"拇指尖到食指根的距离 / 手掌尺寸"，
    因为握拳时拇指往往还是直的，只是贴在了手指上。
  * 所有距离都用"手掌尺寸"(腕->中指根) 归一化，这样手离镜头远近都不影响结果。

三条和"误触"直接相关的设计（v1.1.0 加的）：

  * **裕度置信度**：每个判据返回 0~1 的"离阈值有多远"，一个手势的置信度取它所有
    判据里的最小值。这样 `minConfidence` 才真的能过滤"差一点点"的边界姿势，
    而不是像以前那样永远返回 1.0。
  * **张掌必须带拇指**：手搭在鼠标上时四指是伸直、拇指贴在侧面的，
    只看四指的话和真张掌完全一样。加上拇指判据能拉开 3 倍的差距。
  * **选手机制**：画面里同时出现两只手（比如鼠标手 + 举起来的手）时，
    按"手腕高度 -> 手掌大小"挑一只，而不是让 MediaPipe 按置信度随便选。
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import statistics
from collections import Counter, deque
from typing import Optional, Sequence

# ---------------------------------------------------------------- 关键点索引
WRIST = 0

THUMB_CMC, THUMB_MCP, THUMB_IP, THUMB_TIP = 1, 2, 3, 4

INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP = 5, 6, 7, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP = 9, 10, 11, 12
RING_MCP, RING_PIP, RING_DIP, RING_TIP = 13, 14, 15, 16
PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP = 17, 18, 19, 20

# ---------------------------------------------------------------- 手势枚举
NONE = "NONE"
FIST = "FIST"              # 握拳
OPEN_PALM = "OPEN_PALM"    # 五指张开
VICTORY = "VICTORY"        # 剪刀手 V
THREE = "THREE"            # 三根手指
ROCK = "ROCK"              # 食指 + 小指
POINT = "POINT"            # 只伸食指
THUMB_UP = "THUMB_UP"      # 竖大拇指
PINCH = "PINCH"            # 拇指食指捏合
VOID = "VOID"              # 无量空处：食指与中指并拢/交叉，其余蜷起
PURPLE = "PURPLE"          # 虚式·茈：食指+中指压进掌心、拇指压在上面，无名/小指相对伸直

GESTURES = (NONE, FIST, OPEN_PALM, VICTORY, THREE, ROCK, POINT, THUMB_UP, PINCH, VOID, PURPLE)

#: 预览窗口 / 控制台显示用的中文名
GESTURE_LABELS = {
    NONE: "无",
    FIST: "握拳",
    OPEN_PALM: "张掌",
    VICTORY: "剪刀手",
    THREE: "三指",
    ROCK: "摇滚",
    POINT: "指",
    THUMB_UP: "竖拇指",
    PINCH: "捏合",
    VOID: "无量空处",
    PURPLE: "虚式·茈",
}


# ---------------------------------------------------------------- 可调阈值
@dataclass(frozen=True)
class Thresholds:
    """全部判定阈值。字段名和 gesture_server.py 的命令行参数一一对应。

    带 `_span` 的是"裕度跨度"：判据值刚好等于阈值时裕度为 0，越过 `span` 才是 1。
    跨度越小越严格（越靠近阈值就越没信心）。
    """

    # 四指伸直：PIP 夹角
    finger_angle: float = 150.0
    finger_span: float = 18.0

    # 蜷曲度（弦长/折线长）：伸直 ≈1，蜷起 ≈0.4。和关节角互为补充：
    # 关节角看不出"只弯了 DIP"的手指，弦长比看得出来。
    curl_straight: float = 0.92    # 超过它才算"这根手指是直的"
    curl_curled: float = 0.75      # 低于它就一定不是直的（硬门槛）
    curl_span: float = 0.06

    # 指尖相对掌轴的朝向（余弦）：顺着掌轴伸出 ≈+1，蜷回掌心 ≈-0.7。
    # 这个量把"伸直但贴着掌心"和"真的指出去"分开，而且与手怎么转无关。
    align_min: float = 0.30
    align_span: float = 0.30

    # 五指张开度（拇尖-小指尖 / 手掌）
    open_span: float = 1.10
    open_span_span: float = 0.20

    # 拇指伸直：IP 夹角 + 拇指尖到食指根 / 手掌
    thumb_angle: float = 145.0
    thumb_angle_span: float = 15.0
    thumb_spread: float = 0.45
    thumb_span: float = 0.12

    # 捏合：拇指尖到食指尖 / 手掌
    pinch_ratio: float = 0.32
    pinch_span: float = 0.08
    pinch_reach: float = 1.15
    pinch_reach_span: float = 0.25

    # 张掌额外要求（防"鼠标手"误判）
    open_requires_thumb: bool = True
    open_fan_angle: float = 0.0     # 0 表示关闭；食指与小指"指向"夹角下限
    open_fan_span: float = 6.0

    # 掌心朝向（防"手背朝镜头"误判）
    # 手背摊开五根手指时，四指角度和拇指都和真张掌一样 —— 几何上完全无法区分，
    # 唯一的信息是**掌心朝哪边**。用腕/食指根/小指根三点张成的平面法线来算。
    require_palm: bool = True
    palm_sign: str = "auto"         # auto / positive / negative
    palm_min: float = 0.20          # |facing| 超过它才算"确定朝里/朝外"

    # 无量空处 vs 剪刀手：都是"食指+中指伸直"，只能靠两指张开的角度分。
    # 原作里无量的印是"食指竖起、中指缠绕上去"，两指几乎贴合（≈0~8°）；
    # 剪刀手是张开的（≈20~35°）。阈值给到 15 是因为真实手并拢时也会有 8~12°，
    # 而 span 放宽到 8 是为了别让 minMargin 把这个手势整体毙掉。
    void_max_spread: float = 15.0
    void_span: float = 8.0

    # 无量空处的"指尖兜底"：食指+中指并拢时，中指经常被压在食指后面/轻轻弯着，
    # MediaPipe 会把中指判成"没伸直"（PIP 角 ~130°、curl ~0.9），于是整个姿势
    # 掉进 POINT（只伸食指，也就是赫）。但此时**两个指尖仍然贴在一起**：
    # 实测无量 = 0.06 个手掌，赫（中指蜷进拳）= 2.37 个手掌，差 40 倍。
    # 所以"中指没伸直 + 两指尖够近"也算无量。
    void_gap: float = 0.45        # 食指尖-中指尖 / 手掌 的上限
    void_gap_span: float = 0.20   # 裕度跨度：0.25 -> 1.0，0.45 -> 0.0

    # 无量的拇指是收在掌侧的（实测 thumb_spread≈0.43），赫的拇指是张开的（≈1.98）。
    # 再加一道拇指限制：拇指张得太开就不算无量，交给 POINT（赫）。
    void_thumb_max: float = 1.20
    void_thumb_span: float = 0.40

    # 虚式「茈」：食指和中指**压进掌心**，拇指压在上面；无名指和小指
    # **相对伸直**（不用和地面垂直，只要比中指明显更直，能看出不是握拳）。
    #
    # 为什么不用拇指做判据：真实数据里 A（压进掌心）的 thumb_spread 是
    # 0.39~1.30，B（向前半弯）是 1.27~1.56，两者在 1.27~1.30 重叠；加拇指
    # 硬门槛会把 A 的 231s 那段（1.30）误杀，却放过 B 的 234s（1.27）。
    # 真正分得开的是食指/中指的蜷曲：A 的 a1 3~94、a2 3~74；B 的 a1 96~119、
    # a2 81~110。所以这里只卡食指/中指，拇指只显示不判定。
    purple_index_max: float = 110.0      # 食指压进掌心的角度上限（也是裕度舒适线）
    purple_index_span: float = 20.0
    purple_middle_max: float = 90.0      # 中指同上
    purple_middle_span: float = 20.0
    purple_index_curl: float = 0.95      # 食指弦长比：越蜷越小
    purple_index_curl_span: float = 0.15
    purple_middle_curl: float = 0.85
    purple_middle_curl_span: float = 0.10
    purple_ring_angle: float = 120.0     # 无名指：相对伸直的下限
    purple_ring_angle_span: float = 20.0
    purple_ring_curl: float = 0.88
    purple_ring_curl_comfort: float = 0.85
    purple_ring_curl_span: float = 0.10
    purple_pinky_angle: float = 120.0    # 小指：相对伸直的下限（不要求 150）
    purple_pinky_span: float = 20.0
    purple_pinky_comfort: float = 130.0  # 裕度舒适线：140° 左右才算“很稳”
    purple_pinky_curl: float = 0.70
    purple_pinky_curl_comfort: float = 0.85
    purple_pinky_curl_span: float = 0.10
    # “相对伸直”：无名/小指比中指直多少。握拳时这两个差值是负的。
    purple_min_diff: float = 55.0
    purple_diff_comfort: float = 55.0
    purple_diff_span: float = 15.0




DEFAULT_THRESHOLDS = Thresholds()


# ---------------------------------------------------------------- 基础几何
def _clamp01(value: float) -> float:
    return 0.0 if value < 0.0 else (1.0 if value > 1.0 else value)


def _dist(a, b) -> float:
    """两点在图像平面上的距离（忽略 z）。"""
    return math.hypot(a.x - b.x, a.y - b.y)


def _angle(a, b, c) -> float:
    """返回 ∠ABC，单位角度 (0~180)。"""
    v1x, v1y = a.x - b.x, a.y - b.y
    v2x, v2y = c.x - b.x, c.y - b.y
    n1 = math.hypot(v1x, v1y)
    n2 = math.hypot(v2x, v2y)
    if n1 < 1e-6 or n2 < 1e-6:
        return 180.0
    cos = (v1x * v2x + v1y * v2y) / (n1 * n2)
    cos = max(-1.0, min(1.0, cos))
    return math.degrees(math.acos(cos))


def _up(value: float, threshold: float, span: float) -> float:
    """要求 value >= threshold 时，返回 0~1 的裕度。"""
    if span <= 0.0:
        return 1.0 if value >= threshold else 0.0
    return _clamp01((value - threshold) / span)


def _down(value: float, threshold: float, span: float) -> float:
    """要求 value < threshold 时，返回 0~1 的裕度。"""
    if span <= 0.0:
        return 1.0 if value < threshold else 0.0
    return _clamp01((threshold - value) / span)


def _complex_ambiguous(f: HandFeatures, t: Thresholds) -> bool:
    """无量 / 茈 的“中间态”检测。

    这两个手势的稳定姿势在特征上是两极：
      * 无量：食指伸直（index_straight≈1）、无名指蜷（ring_ext≈0）、拇指收（thumb_out≈0）
      * 茈：  食指不伸（0）、无名指伸（1）、拇指张（1）
    真实长按的数据里，这两个手势分别落在 0/1 两端；误判主要出在两者之间的过渡帧
    （无名指半伸、拇指半张、食指半伸）。这种帧不猜，直接 NONE，让稳定按住的那一边
    去拿票。
    """
    ring_ext = _up(f.curls[3], t.purple_ring_curl, t.purple_ring_curl_span) * \
        _up(f.angles[3], t.purple_ring_angle, t.purple_ring_angle_span)
    thumb_out = _up(f.thumb_spread, 1.0, 0.30)
    index_straight = _up(f.angles[1], t.finger_angle, t.finger_span)
    ring_mid = 0.25 < ring_ext < 0.75
    thumb_mid = 0.25 < thumb_out < 0.75
    index_mid = 0.25 < index_straight < 0.75
    return ring_mid and (thumb_mid or index_mid)


# ---------------------------------------------------------------- 特征提取
@dataclass
class HandFeatures:
    """一只手的可读特征，方便调试和打印。"""

    palm: float                  # 手掌尺寸（腕 -> 中指根）
    angles: tuple                # (拇指, 食指, 中指, 无名指, 小指) 的关节角
    extended: tuple              # 同上，五根手指是否伸直
    pinch_ratio: float           # 拇指尖 <-> 食指尖 / 手掌
    thumb_spread: float          # 拇指尖 <-> 食指根 / 手掌
    index_reach: float           # 食指尖 <-> 腕 / 手掌（判断食指有没有蜷回去）
    fan: float = 0.0             # 食指与小指"指向"的夹角：并拢≈0，张开≈20+
    face: float = 0.0            # 掌心法线 z 分量：需要配合 handedness 才知道是正反面
    spread: float = 0.0          # 食指与中指"指向"的夹角：无量空处≈0，剪刀手≈25
    curls: tuple = ()            # (拇,食,中,无名,小) 的弦长/折线长：伸直≈1，蜷起≈0.4
    aligns: tuple = ()           # 同上，指尖方向与掌轴的余弦：伸出≈1，蜷回≈负
    span: float = 0.0            # 拇尖-小指尖 / 手掌：张开≈1.4，握拳≈0.5
    palm_aspect: float = 0.0     # 掌宽 / 掌长：正面看≈0.5~0.6，侧着看会明显变大
    pair_gap: float = 0.0        # 食指尖-中指尖 / 手掌：两指并拢≈0.06，赫（中指蜷起）≈2.3
    thumb_index_angle: float = 0.0  # 拇指方向与食指方向的夹角：平行≈0，横压/握拳≈60+
    index_tip_dy: float = 0.0       # 中指指尖 y - 食指指尖 y：食指在上时 >0

    @property
    def count(self) -> int:
        """除拇指外伸直的手指数量。"""
        return sum(1 for v in self.extended[1:] if v)

    def describe(self) -> str:
        flags = "".join("1" if v else "0" for v in self.extended)
        curls = "".join(f"{c:.2f}/" for c in self.curls)[:-1] if self.curls else "-"
        return (
            f"thumb/index/middle/ring/pinky={flags} "
            f"curl={curls} span={self.span:.2f} "
            f"pinch={self.pinch_ratio:.2f} spread={self.thumb_spread:.2f} "
            f"reach={self.index_reach:.2f} fan={self.fan:.0f} nz={self.face:+.2f} "
            f"v={self.spread:.0f} gap={self.pair_gap:.2f} "
            f"ti={self.thumb_index_angle:.0f} dy={self.index_tip_dy:+.2f} "
            f"a1={self.angles[1]:.0f} a2={self.angles[2]:.0f}"
        )


def finger_fan(landmarks: Sequence) -> float:
    """食指与小指"指向"的夹角（度）。

    手指并拢搭在鼠标上时两条线的方向几乎平行（≈0）；
    真的把手指张开时会有 15~30 度。只有手指伸直时这个量才有意义。
    """
    ix = landmarks[INDEX_TIP].x - landmarks[INDEX_MCP].x
    iy = landmarks[INDEX_TIP].y - landmarks[INDEX_MCP].y
    px = landmarks[PINKY_TIP].x - landmarks[PINKY_MCP].x
    py = landmarks[PINKY_TIP].y - landmarks[PINKY_MCP].y
    ni = math.hypot(ix, iy)
    np_ = math.hypot(px, py)
    if ni < 1e-6 or np_ < 1e-6:
        return 0.0
    cos = (ix * px + iy * py) / (ni * np_)
    cos = max(-1.0, min(1.0, cos))
    return math.degrees(math.acos(cos))


def _direction(a, b) -> float:
    """a -> b 的方向角（弧度）。"""
    return math.atan2(b.y - a.y, b.x - a.x)


def _angle_between(a: float, b: float) -> float:
    """两个方向角（弧度）之间的夹角，返回 0~180 度。"""
    delta = abs(math.degrees(a - b)) % 360.0
    return min(delta, 360.0 - delta)


def two_finger_spread(landmarks: Sequence) -> float:
    """食指与中指"指向"的夹角（度）。

    并拢或交叉时 ≈0~8，剪刀手张开时 ≈20~35。
    无量空处和剪刀手的唯一区别就在这个数上（两者的手指伸直状态完全相同）。
    只有两指都伸直时才有意义。
    """
    index = _direction(landmarks[INDEX_MCP], landmarks[INDEX_TIP])
    middle = _direction(landmarks[MIDDLE_MCP], landmarks[MIDDLE_TIP])
    delta = abs(math.degrees(index - middle))
    return min(delta, 360.0 - delta)


def finger_curl(landmarks: Sequence, mcp: int, pip: int, dip: int, tip: int) -> float:
    """手指蜷曲度 —— **弦长 / 折线长**，伸直≈1，蜷起来明显小于 1。

    比"单个关节角"可靠得多：一个只弯在 DIP 的手指，PIP 夹角仍然是 180°，
    但弦长已经短了一大截；反过来轻微弯曲时夹角掉得又太猛。
    这个比值只跟三节指骨的长度比有关，**与手的朝向、离镜头远近都无关**。
    """
    arc = (_dist(landmarks[mcp], landmarks[pip]) + _dist(landmarks[pip], landmarks[dip])
           + _dist(landmarks[dip], landmarks[tip]))
    if arc < 1e-9:
        return 0.0
    return _dist(landmarks[mcp], landmarks[tip]) / arc


def finger_align(landmarks: Sequence, mcp: int, tip: int,
                 axis: tuple[float, float]) -> float:
    """指尖方向与"掌轴（腕->中指根）"的余弦：顺着掌轴往外伸≈1，蜷回掌心≈负。

    用来区分"手指伸直但贴着掌心"和"真的指出去"。同样对旋转不敏感，
    因为这把尺子本身也是从手上取的。
    """
    vx = landmarks[tip].x - landmarks[mcp].x
    vy = landmarks[tip].y - landmarks[mcp].y
    n = math.hypot(vx, vy)
    if n < 1e-9:
        return 0.0
    return (vx * axis[0] + vy * axis[1]) / n


def _palm_axis(landmarks: Sequence) -> tuple[float, float]:
    """掌轴：腕 -> 中指根，归一化。"""
    vx = landmarks[MIDDLE_MCP].x - landmarks[WRIST].x
    vy = landmarks[MIDDLE_MCP].y - landmarks[WRIST].y
    n = math.hypot(vx, vy)
    if n < 1e-9:
        return (0.0, -1.0)
    return (vx / n, vy / n)


def hand_span(landmarks: Sequence) -> float:
    """五指张开的跨度：拇指尖到小指尖 / 手掌。张开≈1.3~1.6，握拳≈0.5。"""
    palm = _dist(landmarks[WRIST], landmarks[MIDDLE_MCP])
    if palm < 1e-9:
        return 0.0
    return _dist(landmarks[THUMB_TIP], landmarks[PINKY_TIP]) / palm


def palm_center(landmarks: Sequence) -> tuple[float, float]:
    """掌心在画面里的归一化坐标：腕与中指根的连线中点。

    比用指尖稳（手指动来动去不影响），也比用腕稳（手腕会跟着小臂转）。
    手控视角用的就是这个点。
    """
    return ((landmarks[WRIST].x + landmarks[MIDDLE_MCP].x) / 2.0,
            (landmarks[WRIST].y + landmarks[MIDDLE_MCP].y) / 2.0)


def _z_of(point) -> float:
    return float(getattr(point, "z", 0.0) or 0.0)


def palm_normal_z(landmarks: Sequence) -> float:
    """掌心平面的法线在 z 方向上的分量，归一化到 -1~1。

    用 腕(0)、食指根(5)、小指根(17) 三点张成掌心平面，法线 = (5-0) × (17-0)。
    MediaPipe 的 z 是"越小离镜头越近"，所以法线指向镜头时 z 分量为负。

    **注意**：这个符号只说明"平面朝哪"，还区分不了左右手 —— 左右手是镜像关系，
    同一姿势算出来的符号相反。要判断"是掌心还是手背"必须配合 handedness，
    见 {@link palm_facing}。

    三点近似共线时（比如握拳时指根挤在一起）结果不可信，返回 0。
    """
    ox, oy, oz = landmarks[WRIST].x, landmarks[WRIST].y, _z_of(landmarks[WRIST])
    v1 = (landmarks[INDEX_MCP].x - ox, landmarks[INDEX_MCP].y - oy,
          _z_of(landmarks[INDEX_MCP]) - oz)
    v2 = (landmarks[PINKY_MCP].x - ox, landmarks[PINKY_MCP].y - oy,
          _z_of(landmarks[PINKY_MCP]) - oz)
    nx = v1[1] * v2[2] - v1[2] * v2[1]
    ny = v1[2] * v2[0] - v1[0] * v2[2]
    nz = v1[0] * v2[1] - v1[1] * v2[0]
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length < 1e-9:
        return 0.0
    return nz / length


def palm_facing(face: float, handedness: str = "?",
                thresholds: Thresholds = DEFAULT_THRESHOLDS) -> float:
    """把掌心法线翻译成"朝镜头为正"的朝向值（-1~1）。

    左右手镜像，所以符号要按 handedness 翻一下：
      * 左手掌心朝镜头 -> face > 0
      * 右手掌心朝镜头 -> face < 0
    MediaPipe 的 handedness 是在"镜像画面"假设下给出的，而我们的画面确实左右翻转了
    （`cv2.flip`），所以这里直接拿标签用，不用再翻。标签认不出来（"?"）时按左手算。

    ``palm_sign`` 可以强制指定正负（给"标签一直报错"的摄像头留个手动挡）。
    """
    mode = (thresholds.palm_sign or "auto").lower()
    if mode == "positive":
        expected = 1.0
    elif mode == "negative":
        expected = -1.0
    else:
        expected = -1.0 if (handedness or "").strip().lower() == "right" else 1.0
    return face * expected


def extract_features(landmarks: Sequence,
                     thresholds: Thresholds = DEFAULT_THRESHOLDS) -> HandFeatures:
    """从 21 个关键点里算出各种比值。landmarks[i] 需要带 .x / .y 属性。"""
    t = thresholds

    palm = _dist(landmarks[WRIST], landmarks[MIDDLE_MCP])
    if palm < 1e-5:
        palm = 1e-5

    # 四指：∠(MCP, PIP, TIP)
    index_angle = _angle(landmarks[INDEX_MCP], landmarks[INDEX_PIP], landmarks[INDEX_TIP])
    middle_angle = _angle(landmarks[MIDDLE_MCP], landmarks[MIDDLE_PIP], landmarks[MIDDLE_TIP])
    ring_angle = _angle(landmarks[RING_MCP], landmarks[RING_PIP], landmarks[RING_TIP])
    pinky_angle = _angle(landmarks[PINKY_MCP], landmarks[PINKY_PIP], landmarks[PINKY_TIP])

    thumb_angle = _angle(landmarks[THUMB_MCP], landmarks[THUMB_IP], landmarks[THUMB_TIP])
    thumb_spread = _dist(landmarks[THUMB_TIP], landmarks[INDEX_MCP]) / palm
    pinch_ratio = _dist(landmarks[THUMB_TIP], landmarks[INDEX_TIP]) / palm
    index_reach = _dist(landmarks[INDEX_TIP], landmarks[WRIST]) / palm

    # 拇指与食指的“平行度”，以及“食指在上、中指在下”的竖直差。
    # 新茈（握拳变体）靠这两个量 + 4/5 的弯曲程度和普通握拳分开。
    thumb_index_angle = _angle_between(
        _direction(landmarks[THUMB_MCP], landmarks[THUMB_TIP]),
        _direction(landmarks[INDEX_MCP], landmarks[INDEX_TIP]))
    index_tip_dy = landmarks[MIDDLE_TIP].y - landmarks[INDEX_TIP].y

    # 每根手指的"弦长/折线长"——比单个关节角可靠得多，见 finger_curl 的说明
    curls = (
        finger_curl(landmarks, THUMB_CMC, THUMB_MCP, THUMB_IP, THUMB_TIP),
        finger_curl(landmarks, INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP),
        finger_curl(landmarks, MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP),
        finger_curl(landmarks, RING_MCP, RING_PIP, RING_DIP, RING_TIP),
        finger_curl(landmarks, PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP),
    )

    # 指尖相对"掌轴"的朝向：顺着往外伸≈+1，蜷回掌心≈负
    axis = _palm_axis(landmarks)
    aligns = (
        0.0,
        finger_align(landmarks, INDEX_MCP, INDEX_TIP, axis),
        finger_align(landmarks, MIDDLE_MCP, MIDDLE_TIP, axis),
        finger_align(landmarks, RING_MCP, RING_TIP, axis),
        finger_align(landmarks, PINKY_MCP, PINKY_TIP, axis),
    )

    thumb_extended = (thumb_angle > t.thumb_angle and thumb_spread > t.thumb_spread
                      and curls[0] > t.curl_curled)

    # "伸直"现在要两条都成立：关节角够大 **且** 弦长比够大。
    # 后者专门拦"只弯了一个关节"的手指 —— 那种手指的 PIP 角仍然是 180°。
    extended = (
        thumb_extended,
        index_angle > t.finger_angle and curls[1] > t.curl_curled,
        middle_angle > t.finger_angle and curls[2] > t.curl_curled,
        ring_angle > t.finger_angle and curls[3] > t.curl_curled,
        pinky_angle > t.finger_angle and curls[4] > t.curl_curled,
    )
    angles = (thumb_angle, index_angle, middle_angle, ring_angle, pinky_angle)

    return HandFeatures(palm, angles, extended, pinch_ratio, thumb_spread,
                        index_reach, finger_fan(landmarks), palm_normal_z(landmarks),
                        two_finger_spread(landmarks), curls, aligns,
                        hand_span(landmarks),
                        _dist(landmarks[INDEX_MCP], landmarks[PINKY_MCP]) / palm,
                        _dist(landmarks[INDEX_TIP], landmarks[MIDDLE_TIP]) / palm,
                        thumb_index_angle, index_tip_dy)


def classify(landmarks: Sequence,
             thresholds: Thresholds = DEFAULT_THRESHOLDS,
             handedness: str = "?") -> tuple[str, float, HandFeatures]:
    """从关键点直接判定。等价于 extract_features + classify_features。"""
    return classify_features(extract_features(landmarks, thresholds), handedness, thresholds)


def classify_features(f: HandFeatures,
                      handedness: str = "?",
                      thresholds: Thresholds = DEFAULT_THRESHOLDS) -> tuple[str, float, HandFeatures]:
    """从已经算好的特征判定。返回 (手势, 0~1 的裕度置信度, 特征)。

    规则是按"从具体到宽松"的顺序排列的，第一条命中的就是结果。
    置信度取该规则所有判据裕度的最小值：越靠近阈值越接近 0。

    ``handedness`` 是 MediaPipe 给的 Left/Right，只用来判断"掌心朝哪边"
    （左右手镜像，法线符号相反）。认不出来时按左手算。
    """
    t = thresholds
    thumb, index, middle, ring, pinky = f.extended
    angles = f.angles

    # 视频版茈（2026-12-10 实机）：食指/中指伸直并拢（a1/a2 > 130、v <= 12），
    # 拇指贴着/捏住它们（pinch <= 0.80、thumb_spread >= 1.00），无名/小指伸直。
    # 这个姿势常常是手背朝镜头（facing ≈ -0.25），所以必须放在掌心门之前。
    if (f.angles[1] > 130.0 and f.angles[2] > 130.0
            and f.spread <= 12.0
            and f.pinch_ratio <= 0.80
            and f.thumb_spread >= 1.00
            and f.angles[3] > 120.0 and f.angles[4] > 120.0
            and f.curls[3] > 0.80 and f.curls[4] > 0.75):
        return PURPLE, _clamp01(min(
            _up(f.angles[1], 130.0, 15.0), _up(f.angles[2], 130.0, 15.0),
            _down(f.spread, 12.0, 6.0),
            _down(f.pinch_ratio, 0.80, 0.20),
            _up(f.thumb_spread, 1.00, 0.30),
            _up(f.angles[3], 120.0, 20.0), _up(f.angles[4], 120.0, 20.0),
            _up(f.curls[3], 0.80, 0.10), _up(f.curls[4], 0.75, 0.10),
        )), f

    # 手背朝镜头：摊开的手一律不做判定。
    # 手背摊开时四指角度、拇指张开度都和真张掌一模一样，纯几何区分不了 ——
    # 掌心法线的朝向是唯一的信息。握拳/捏合这类"蜷起来"的姿势法线不可靠，不参与。
    if t.require_palm and f.count >= 2:
        facing = palm_facing(f.face, handedness, t)
        if facing < -t.palm_min:
            return NONE, 0.0, f

    # 无量 / 茈 的中间态不猜，直接 NONE（详见 _complex_ambiguous）
    if _complex_ambiguous(f, t):
        return NONE, 0.0, f

    def up(i: int) -> float:
        """这根手指"确实伸直"的置信度：关节角 + 弦长比，取更差的那个。

        curl 只在"伸直"这一侧可靠（真实数据里伸直的手指弦长比稳定在 0.98~1.00）。
        它能拦住"PIP 角度很大但手指其实没伸直"的姿势 —— 这种手指在 2D 里
        很容易被关节角单独判成伸开。
        """
        return min(_up(angles[i], t.finger_angle, t.finger_span),
                   _up(f.curls[i], t.curl_straight, t.curl_span))

    def down(i: int) -> float:
        """这根手指"确实蜷起"的置信度。

        **只用关节角**：真实数据里蜷起的手指弦长比在 0.70~0.85 之间，和伸直的
        0.98 挨得太近；指尖朝向（align）在 2D 投影上更不可靠（蜷起来的手指
        在画面里仍然朝外）。所以这两项只做参考显示，不参与判定。
        """
        return _down(angles[i], t.finger_angle, t.finger_span)

    thumb_margin = min(
        _up(angles[0], t.thumb_angle, t.thumb_angle_span),
        _up(f.thumb_spread, t.thumb_spread, t.thumb_span),
    )

    def best(*margins: float) -> float:
        return min(margins) if margins else 0.0

    # 1) 拇指 + 食指捏在一起，其余三指蜷起 -> 捏合
    #    （还要要求食指没有蜷回掌心，否则握拳时指尖也贴在一起，会被误判成捏合）
    if (f.pinch_ratio < t.pinch_ratio
            and f.index_reach > t.pinch_reach
            and not middle and not ring and not pinky):
        return PINCH, best(
            _down(f.pinch_ratio, t.pinch_ratio, t.pinch_span),
            _up(f.index_reach, t.pinch_reach, t.pinch_reach_span),
            down(2), down(3), down(4),
        ), f

    # 2) 四指全伸 +（默认要求）拇指也张开 -> 张掌
    #    只看四指的话，"手搭在鼠标上"和真张掌一模一样 —— 拇指是唯一的区分点。
    #    所以拇指（以及可选的扇形）是**硬条件**：不满足就往下走，最后落到 NONE，
    #    而不是"判成张掌但置信度 0" —— 少一层依赖，附属那边也不会看到这个信号。
    fan_ok = t.open_fan_angle <= 0.0 or f.fan >= t.open_fan_angle
    if index and middle and ring and pinky and fan_ok and (thumb or not t.open_requires_thumb):
        margins = [up(1), up(2), up(3), up(4)]
        if t.open_requires_thumb:
            margins.append(thumb_margin)
        if t.open_fan_angle > 0.0:
            margins.append(_up(f.fan, t.open_fan_angle, t.open_fan_span))
        return OPEN_PALM, best(*margins), f

    # 3) 食指 + 中指 + 无名指 -> 三指
    if index and middle and ring and not pinky:
        return THREE, best(up(1), up(2), up(3), down(4)), f

    # 3.4) 虚式·茈：食指和中指压进掌心，拇指压在上面；无名指/小指相对伸直。
    #      食指/中指：压进掌心（a1<110、a2<90；真实 A 手型 a1 3~94、a2 3~74）。
    #      无名/小指：不要求 >150，只要求比中指明显更直（a3>120、a4>120，
    #      且 a3-a2>55、a4-a2>55）；握拳时 a3/a4 只有 10~45，差值为负。
    #      拇指不参与：A/B 的 thumb_spread 在 1.27~1.30 重叠，硬卡会两头误杀。
    #      必须排在无量前面：无量要求 ring/pinky 不伸，茈则是 ring 伸直。
    a1, a2, a3, a4 = f.angles[1], f.angles[2], f.angles[3], f.angles[4]
    d32, d42 = a3 - a2, a4 - a2
    if (a1 < t.purple_index_max and a2 < t.purple_middle_max
            and a3 > t.purple_ring_angle and f.curls[3] > t.purple_ring_curl
            and a4 > t.purple_pinky_angle and f.curls[4] > t.purple_pinky_curl
            and d32 > t.purple_min_diff and d42 > t.purple_min_diff):
        return PURPLE, best(
            _down(a1, t.purple_index_max, t.purple_index_span),
            _down(f.curls[1], t.purple_index_curl, t.purple_index_curl_span),
            _down(a2, t.purple_middle_max, t.purple_middle_span),
            _down(f.curls[2], t.purple_middle_curl, t.purple_middle_curl_span),
            _up(a3, t.purple_ring_angle, t.purple_ring_angle_span),
            _up(f.curls[3], t.purple_ring_curl_comfort, t.purple_ring_curl_span),
            _up(a4, t.purple_pinky_comfort, t.purple_pinky_span),
            _up(f.curls[4], t.purple_pinky_curl_comfort, t.purple_pinky_curl_span),
            _up(d32, t.purple_diff_comfort, t.purple_diff_span),
            _up(d42, t.purple_diff_comfort, t.purple_diff_span),
        ), f

    # 3.5) 食指 + 中指，且两指并拢/交叉 -> 无量空处
    #      正常的"两指并拢"中指是伸直的；但很多人会把中指藏在食指后面/轻轻压弯，
    #      MediaPipe 会把中指判成"没伸直"（角度和弦长比都不够），于是掉进 POINT（赫）。
    #      实测这时两指尖仍然贴在一起（gap≈0.06），而赫（中指蜷进拳）是 2.3，
    #      所以用"中指伸直 **或** 两指尖够近"来兜住无量。
    #      必须排在剪刀手前面，否则永远进不来。
    gap_conf = _down(f.pair_gap, t.void_gap, t.void_gap_span)
    thumb_conf = _down(f.thumb_spread, t.void_thumb_max, t.void_thumb_span)
    if index and not ring and not pinky and f.spread <= t.void_max_spread \
            and f.thumb_spread < t.void_thumb_max \
            and (middle or f.pair_gap <= t.void_gap):
        middle_conf = max(up(2), gap_conf)
        return VOID, best(up(1), middle_conf, down(3), down(4), thumb_conf,
                          _down(f.spread, t.void_max_spread, t.void_span)), f

    # 4) 食指 + 中指 -> 剪刀手
    if index and middle and not ring and not pinky:
        return VICTORY, best(up(1), up(2), down(3), down(4),
                             _up(f.spread, t.void_max_spread, t.void_span)), f

    # 5) 食指 + 小指 -> 摇滚
    if index and pinky and not middle and not ring:
        return ROCK, best(up(1), down(2), down(3), up(4)), f

    # 6) 只伸食指 -> 指
    if index and not middle and not ring and not pinky:
        return POINT, best(up(1), down(2), down(3), down(4)), f

    # 6.5) 2026-12-10 试的“10010 握拳变体”已移除；茈走上面的 3.4
    #      （食指/中指蜷进掌心，无名/小指相对伸直，拇指压在上面）。

    # 7) 只伸拇指 -> 竖大拇指
    if thumb and not index and not middle and not ring and not pinky:
        return THUMB_UP, best(thumb_margin, down(1), down(2), down(3), down(4)), f

    # 8) 四指全蜷 -> 握拳（不管拇指）
    if not index and not middle and not ring and not pinky:
        return FIST, best(down(1), down(2), down(3), down(4)), f

    return NONE, 0.0, f


# ---------------------------------------------------------------- 特征平滑
def smooth_features(history: Sequence[HandFeatures],
                    thresholds: Thresholds = DEFAULT_THRESHOLDS) -> HandFeatures:
    """把最近几帧的特征**逐项取中位数**，用来压掉单帧抖动。

    为什么在特征层平滑而不是在结果层：一帧噪声可能把一个"张掌"掰成"三指"，
    结果层的投票要再等 4 帧才能纠正；在特征层取中位数，单个离谱的关节角会
    直接被邻居拉回来，后面的规则看到的已经是稳的姿势。

    用中位数而不是平均：中位数对单帧离群值完全免疫，平均会被它拖走。
    """
    if not history:
        raise ValueError("history 不能为空")
    last = history[-1]
    if len(history) == 1:
        return last

    def med(values):
        return statistics.median(values)

    angles = tuple(med([h.angles[i] for h in history]) for i in range(5))
    curls = tuple(med([h.curls[i] for h in history]) for i in range(len(last.curls)))
    aligns = tuple(med([h.aligns[i] for h in history]) for i in range(len(last.aligns)))

    thumb_straight = (angles[0] > thresholds.thumb_angle
                      and med([h.thumb_spread for h in history]) > thresholds.thumb_spread
                      and curls[0] > thresholds.curl_curled)
    extended = (thumb_straight,
                angles[1] > thresholds.finger_angle and curls[1] > thresholds.curl_curled,
                angles[2] > thresholds.finger_angle and curls[2] > thresholds.curl_curled,
                angles[3] > thresholds.finger_angle and curls[3] > thresholds.curl_curled,
                angles[4] > thresholds.finger_angle and curls[4] > thresholds.curl_curled)

    return HandFeatures(
        palm=med([h.palm for h in history]),
        angles=angles,
        extended=extended,
        pinch_ratio=med([h.pinch_ratio for h in history]),
        thumb_spread=med([h.thumb_spread for h in history]),
        index_reach=med([h.index_reach for h in history]),
        fan=med([h.fan for h in history]),
        face=med([h.face for h in history]),
        spread=med([h.spread for h in history]),
        curls=curls,
        aligns=aligns,
        span=med([h.span for h in history]),
        palm_aspect=med([h.palm_aspect for h in history]),
        pair_gap=med([h.pair_gap for h in history]),
        thumb_index_angle=med([h.thumb_index_angle for h in history]),
        index_tip_dy=med([h.index_tip_dy for h in history]),
    )


# ---------------------------------------------------------------- 选手
#: 可选的选手策略
HAND_POLICIES = ("highest", "largest", "first")


@dataclass
class HandCandidate:
    """画面里的一只手（MediaPipe 的原始结果 + 算好的特征）。"""

    index: int
    landmarks: Sequence
    features: HandFeatures
    handedness: str = "?"
    score: float = 0.0

    @property
    def wrist_x(self) -> float:
        return self.landmarks[WRIST].x

    @property
    def wrist_y(self) -> float:
        return self.landmarks[WRIST].y

    def describe(self) -> str:
        return (f"#{self.index} {self.handedness} y={self.wrist_y:.2f} "
                f"palm={self.features.palm:.3f} | {self.features.describe()}")


def select_hand(candidates: Sequence[HandCandidate],
                policy: str = "highest",
                zone_bottom: float = 0.92,
                min_palm: float = 0.03) -> Optional[HandCandidate]:
    """从画面里的若干只手挑出"用来做手势"的那只。

    先按激活区过滤（手腕在 zone_bottom 以上、手掌够大），再按策略挑：

    * ``highest``：手腕位置最靠上（y 最小）的 —— 举起来的手比搭在桌上的手高，
      默认用这个。
    * ``largest``：手掌最大的（离镜头最近）。
    * ``first``：MediaPipe 给的第 0 只（和 v1.0.0 的行为一致）。

    没有一只手满足条件就返回 None —— 也就是"没看到手势手"。
    """
    if not candidates:
        return None
    eligible = [c for c in candidates
                if c.wrist_y <= zone_bottom and c.features.palm >= min_palm]
    if not eligible:
        return None
    if policy == "largest":
        return min(eligible, key=lambda c: (-c.features.palm, c.wrist_y))
    if policy == "first":
        return min(eligible, key=lambda c: c.index)
    return min(eligible, key=lambda c: (c.wrist_y, -c.features.palm))


# ---------------------------------------------------------------- 时间平滑
class GestureStabilizer:
    """滑动窗口投票，避免手一抖就触发动作。

    只有窗口里某个手势的票数 >= min_votes 时才算"确认"，并且只在
    "确认结果发生变化"时返回新的手势，其余情况返回 None。

    置信度有两个：``confidence`` 是投票比例，``margin`` 是确认结果的平均裕度。
    两个都要看 —— 投票比例高只说明"稳"，裕度高才说明"像"。
    """

    def __init__(self, window: int = 6, min_votes: int = 4):
        if min_votes > window:
            min_votes = window
        self.window = window
        self.min_votes = min_votes
        self._history: deque[tuple[str, float]] = deque(maxlen=window)
        self.current = NONE
        self.confidence = 0.0
        self.margin = 0.0

    def reset(self) -> None:
        self._history.clear()
        self.current = NONE
        self.confidence = 0.0
        self.margin = 0.0

    def update(self, gesture: str, margin: float = 1.0) -> Optional[str]:
        self._history.append((gesture, margin))
        counter = Counter(name for name, _ in self._history)
        best, votes = counter.most_common(1)[0]
        self.confidence = votes / self.window

        changed = None
        if votes >= self.min_votes and best != self.current:
            self.current = best
            changed = best

        # margin 每帧都按"当前标签在窗口里的平均裕度"重算。
        # 以前只在标签变化时算一次，mod 端会一直拿着确认那一刻的值：
        # 如果那一刻窗口里混了过渡帧，裕度会永远低于阈值，姿势再稳也不触发。
        same = [m for name, m in self._history if name == self.current]
        self.margin = sum(same) / len(same) if same else 0.0
        return changed
