"""
test_gestures.py -- 不接摄像头，用"人造手"验证 classify() 的判定逻辑。

这是几何/阈值测试，不是真机测试：它保证每个手势分支都能被正确走到，
真实摄像头的效果仍然要你自己试。
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass

import gestures as G


@dataclass
class LM:
    x: float
    y: float
    z: float = 0.0


def _dir(angle: float) -> tuple[float, float]:
    return math.cos(angle), math.sin(angle)


def _finger(mcp, base_angle, lengths, curl):
    """给定指根、朝向、三节长度和蜷曲度(0~1)，返回 [MCP, PIP, DIP, TIP]。"""
    mcp_bend = math.radians(78.0) * curl
    pip_bend = math.radians(95.0) * curl
    dip_bend = math.radians(60.0) * curl

    pts = [mcp]
    angle = base_angle + mcp_bend
    for length, bend in zip(lengths, (0.0, pip_bend, dip_bend)):
        angle += bend
        dx, dy = _dir(angle)
        pts.append((pts[-1][0] + dx * length, pts[-1][1] + dy * length))
    return pts


def make_hand(fingers_extended: dict[str, bool], thumb_extended: bool) -> list[LM]:
    """造一只"正面手势"的手，坐标是归一化图像坐标（y 向下）。"""
    wrist = (0.500, 0.860)
    index_mcp = (0.445, 0.665)
    middle_mcp = (0.500, 0.650)
    ring_mcp = (0.552, 0.665)
    pinky_mcp = (0.597, 0.700)

    up = -math.pi / 2  # 手指朝上

    spec = {
        "index": (index_mcp, up + math.radians(-3), (0.078, 0.047, 0.036)),
        "middle": (middle_mcp, up, (0.088, 0.052, 0.039)),
        "ring": (ring_mcp, up + math.radians(3), (0.080, 0.048, 0.037)),
        "pinky": (pinky_mcp, up + math.radians(8), (0.062, 0.039, 0.031)),
    }

    points: list[tuple[float, float]] = [(0.0, 0.0)] * 21
    points[G.WRIST] = wrist

    for name, (mcp, base, lengths) in spec.items():
        curl = 0.0 if fingers_extended.get(name, False) else 1.0
        pts = _finger(mcp, base, lengths, curl)
        offset = {"index": 5, "middle": 9, "ring": 13, "pinky": 17}[name]
        for i, p in enumerate(pts):
            points[offset + i] = p

    # 拇指：张开时朝左上、离食指根很远；收起来时贴着掌心
    thumb_cmc = (0.452, 0.800)
    if thumb_extended:
        thumb = _finger(thumb_cmc, math.radians(-150), (0.055, 0.045, 0.035), 0.0)
    else:
        thumb = _finger(thumb_cmc, math.radians(-75), (0.050, 0.042, 0.032), 0.0)
    for i, p in enumerate(thumb):
        points[G.THUMB_CMC + i] = p

    return [LM(x, y) for x, y in points]


def _pinch_hand() -> list[LM]:
    """拇指和食指捏在一起，其余三指蜷起。"""
    lms = make_hand({"index": True, "middle": False, "ring": False, "pinky": False}, thumb_extended=True)
    tip = lms[G.INDEX_TIP]
    lms[G.THUMB_TIP].x = tip.x + 0.004
    lms[G.THUMB_TIP].y = tip.y + 0.004
    return lms


CASES = [
    ("握拳", make_hand({}, thumb_extended=False), G.FIST),
    ("张掌", make_hand({"index": True, "middle": True, "ring": True, "pinky": True}, True), G.OPEN_PALM),
    ("剪刀手", make_hand({"index": True, "middle": True}, False), G.VICTORY),
    ("三指", make_hand({"index": True, "middle": True, "ring": True}, False), G.THREE),
    ("摇滚", make_hand({"index": True, "pinky": True}, False), G.ROCK),
    ("食指", make_hand({"index": True}, False), G.POINT),
    ("竖拇指", make_hand({}, True), G.THUMB_UP),
    ("捏合", _pinch_hand(), G.PINCH),
]


def main() -> int:
    failures = 0
    for name, lms, expected in CASES:
        got, _, feats = G.classify(lms)
        ok = got == expected
        failures += 0 if ok else 1
        print(f"{'OK ' if ok else 'FAIL'}  {name:<6} 期望 {expected:<10} 实际 {got:<10} | {feats.describe()}")

    # 平滑器：抖动时不应该误触发，稳定后才触发一次
    stab = G.GestureStabilizer(window=6, min_votes=4)
    changes = []
    for frame in ["FIST", "FIST", "POINT", "FIST", "FIST", "FIST", "FIST", "FIST"]:
        out = stab.update(frame)
        if out:
            changes.append(out)
    ok = changes == ["FIST"]
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  平滑器  期望 ['FIST'] 实际 {changes}")

    print("\n全部通过" if failures == 0 else f"\n{failures} 个用例失败")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
