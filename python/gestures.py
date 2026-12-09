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
"""

from __future__ import annotations

import math
from collections import Counter, deque
from dataclasses import dataclass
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
FINGER_STRAIGHT_ANGLE = 150.0   # PIP 夹角大于这个值 -> 伸直
THUMB_STRAIGHT_ANGLE = 145.0    # 拇指 IP 夹角阈值
THUMB_SPREAD_RATIO = 0.45       # 拇指尖到食指根 / 手掌 > 这个值 -> 算张开
PINCH_RATIO = 0.32              # 拇指尖到食指尖 / 手掌 < 这个值 -> 捏合
PINCH_MIN_INDEX_REACH = 1.15    # 捏合还要求食指没蜷回掌心，否则握拳会被误判


# ---------------------------------------------------------------- 基础几何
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

    @property
    def count(self) -> int:
        """除拇指外伸直的手指数量。"""
        return sum(1 for v in self.extended[1:] if v)

    def describe(self) -> str:
        flags = "".join("1" if v else "0" for v in self.extended)
        return (
            f"thumb/index/middle/ring/pinky={flags} "
            f"pinch={self.pinch_ratio:.2f} spread={self.thumb_spread:.2f} "
            f"reach={self.index_reach:.2f}"
        )


def extract_features(landmarks: Sequence) -> HandFeatures:
    """从 21 个关键点里算出各种比值。landmarks[i] 需要带 .x / .y 属性。"""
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

    thumb_extended = thumb_angle > THUMB_STRAIGHT_ANGLE and thumb_spread > THUMB_SPREAD_RATIO

    extended = (
        thumb_extended,
        index_angle > FINGER_STRAIGHT_ANGLE,
        middle_angle > FINGER_STRAIGHT_ANGLE,
        ring_angle > FINGER_STRAIGHT_ANGLE,
        pinky_angle > FINGER_STRAIGHT_ANGLE,
    )
    angles = (thumb_angle, index_angle, middle_angle, ring_angle, pinky_angle)

    return HandFeatures(palm, angles, extended, pinch_ratio, thumb_spread, index_reach)


def classify(landmarks: Sequence) -> tuple[str, float, HandFeatures]:
    """返回 (手势, 0~1 的粗略置信度, 特征)。

    规则是按"从具体到宽松"的顺序排列的，第一条命中的就是结果。
    """
    f = extract_features(landmarks)
    thumb, index, middle, ring, pinky = f.extended

    # 1) 拇指 + 食指捏在一起，其余三指蜷起 -> 捏合
    #    （还要要求食指没有蜷回掌心，否则握拳时指尖也贴在一起，会被误判成捏合）
    if (f.pinch_ratio < PINCH_RATIO
            and f.index_reach > PINCH_MIN_INDEX_REACH
            and not middle and not ring and not pinky):
        return PINCH, 1.0, f

    # 2) 四指全伸（拇指随意）-> 张掌
    if index and middle and ring and pinky:
        return OPEN_PALM, 1.0, f

    # 3) 食指 + 中指 + 无名指 -> 三指
    if index and middle and ring and not pinky:
        return THREE, 1.0, f

    # 4) 食指 + 中指 -> 剪刀手
    if index and middle and not ring and not pinky:
        return VICTORY, 1.0, f

    # 5) 食指 + 小指 -> 摇滚
    if index and pinky and not middle and not ring:
        return ROCK, 1.0, f

    # 6) 只伸食指 -> 指
    if index and not middle and not ring and not pinky:
        return POINT, 1.0, f

    # 7) 只伸拇指 -> 竖大拇指
    if thumb and not index and not middle and not ring and not pinky:
        return THUMB_UP, 1.0, f

    # 8) 四指全蜷 -> 握拳（不管拇指）
    if not index and not middle and not ring and not pinky:
        return FIST, 1.0, f

    return NONE, 0.0, f


# ---------------------------------------------------------------- 时间平滑
class GestureStabilizer:
    """滑动窗口投票，避免手一抖就触发动作。

    只有窗口里某个手势的票数 >= min_votes 时才算"确认"，并且只在
    "确认结果发生变化"时返回新的手势，其余情况返回 None。
    """

    def __init__(self, window: int = 6, min_votes: int = 4):
        if min_votes > window:
            min_votes = window
        self.window = window
        self.min_votes = min_votes
        self._history: deque[str] = deque(maxlen=window)
        self.current = NONE
        self.confidence = 0.0

    def reset(self) -> None:
        self._history.clear()
        self.current = NONE
        self.confidence = 0.0

    def update(self, gesture: str) -> Optional[str]:
        self._history.append(gesture)
        counter = Counter(self._history)
        best, votes = counter.most_common(1)[0]
        self.confidence = votes / self.window

        if votes >= self.min_votes and best != self.current:
            self.current = best
            return best
        return None
