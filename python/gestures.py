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

GESTURES = (NONE, FIST, OPEN_PALM, VICTORY, THREE, ROCK, POINT, THUMB_UP, PINCH)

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

    @property
    def count(self) -> int:
        """除拇指外伸直的手指数量。"""
        return sum(1 for v in self.extended[1:] if v)

    def describe(self) -> str:
        flags = "".join("1" if v else "0" for v in self.extended)
        return (
            f"thumb/index/middle/ring/pinky={flags} "
            f"pinch={self.pinch_ratio:.2f} spread={self.thumb_spread:.2f} "
            f"reach={self.index_reach:.2f} fan={self.fan:.0f} nz={self.face:+.2f}"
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

    thumb_extended = thumb_angle > t.thumb_angle and thumb_spread > t.thumb_spread

    extended = (
        thumb_extended,
        index_angle > t.finger_angle,
        middle_angle > t.finger_angle,
        ring_angle > t.finger_angle,
        pinky_angle > t.finger_angle,
    )
    angles = (thumb_angle, index_angle, middle_angle, ring_angle, pinky_angle)

    return HandFeatures(palm, angles, extended, pinch_ratio, thumb_spread,
                        index_reach, finger_fan(landmarks), palm_normal_z(landmarks))


def classify(landmarks: Sequence,
             thresholds: Thresholds = DEFAULT_THRESHOLDS,
             handedness: str = "?") -> tuple[str, float, HandFeatures]:
    """返回 (手势, 0~1 的裕度置信度, 特征)。

    规则是按"从具体到宽松"的顺序排列的，第一条命中的就是结果。
    置信度取该规则所有判据裕度的最小值：越靠近阈值越接近 0。

    ``handedness`` 是 MediaPipe 给的 Left/Right，只用来判断"掌心朝哪边"
    （左右手镜像，法线符号相反）。认不出来时按左手算。
    """
    t = thresholds
    f = extract_features(landmarks, t)
    thumb, index, middle, ring, pinky = f.extended
    angles = f.angles

    # 手背朝镜头：摊开的手一律不做判定。
    # 手背摊开时四指角度、拇指张开度都和真张掌一模一样，纯几何区分不了 ——
    # 掌心法线的朝向是唯一的信息。握拳/捏合这类"蜷起来"的姿势法线不可靠，不参与。
    if t.require_palm and f.count >= 2:
        facing = palm_facing(f.face, handedness, t)
        if facing < -t.palm_min:
            return NONE, 0.0, f

    def up(i: int) -> float:
        return _up(angles[i], t.finger_angle, t.finger_span)

    def down(i: int) -> float:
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

    # 4) 食指 + 中指 -> 剪刀手
    if index and middle and not ring and not pinky:
        return VICTORY, best(up(1), up(2), down(3), down(4)), f

    # 5) 食指 + 小指 -> 摇滚
    if index and pinky and not middle and not ring:
        return ROCK, best(up(1), down(2), down(3), up(4)), f

    # 6) 只伸食指 -> 指
    if index and not middle and not ring and not pinky:
        return POINT, best(up(1), down(2), down(3), down(4)), f

    # 7) 只伸拇指 -> 竖大拇指
    if thumb and not index and not middle and not ring and not pinky:
        return THUMB_UP, best(thumb_margin, down(1), down(2), down(3), down(4)), f

    # 8) 四指全蜷 -> 握拳（不管拇指）
    if not index and not middle and not ring and not pinky:
        return FIST, best(down(1), down(2), down(3), down(4)), f

    return NONE, 0.0, f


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

        if votes >= self.min_votes and best != self.current:
            same = [m for name, m in self._history if name == best]
            self.margin = sum(same) / len(same) if same else 0.0
            self.current = best
            return best
        return None
