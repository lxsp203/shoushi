"""
test_gestures.py -- 不接摄像头，用"人造手"验证 classify() / select_hand() 的判定逻辑。

这是几何/阈值测试，不是真机测试：它保证每个手势分支都能被正确走到、
以及"误触场景"能被正确拒绝，真实摄像头的效果仍然要你自己试。
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass, replace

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


def make_hand(fingers_extended: dict[str, bool], thumb_extended: bool,
              fan_scale: float = 1.0) -> list[LM]:
    """造一只"正面手势"的手，坐标是归一化图像坐标（y 向下）。

    ``fan_scale``：手指张开程度。1 = 正常张开，0 = 四指完全平行（像搭在鼠标上）。
    """
    wrist = (0.500, 0.860)
    index_mcp = (0.445, 0.665)
    middle_mcp = (0.500, 0.650)
    ring_mcp = (0.552, 0.665)
    pinky_mcp = (0.597, 0.700)

    up = -math.pi / 2  # 手指朝上

    spec = {
        "index": (index_mcp, up + math.radians(-3 * fan_scale), (0.078, 0.047, 0.036)),
        "middle": (middle_mcp, up, (0.088, 0.052, 0.039)),
        "ring": (ring_mcp, up + math.radians(3 * fan_scale), (0.080, 0.048, 0.037)),
        "pinky": (pinky_mcp, up + math.radians(8 * fan_scale), (0.062, 0.039, 0.031)),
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


def _shift(lms: list[LM], dx: float = 0.0, dy: float = 0.0) -> list[LM]:
    return [LM(p.x + dx, p.y + dy, p.z) for p in lms]


def _scale(lms: list[LM], k: float) -> list[LM]:
    """以手腕为中心缩放，模拟"离镜头更近/更远"。"""
    w = lms[G.WRIST]
    return [LM(w.x + (p.x - w.x) * k, w.y + (p.y - w.y) * k, p.z) for p in lms]


def _mirror(lms: list[LM]) -> list[LM]:
    """以手腕为轴左右翻面 —— 这就是"同一只手换成手背朝镜头"的样子。"""
    w = lms[G.WRIST]
    return [LM(2 * w.x - p.x, p.y, p.z) for p in lms]


#: "真张掌"：五指全开
OPEN_HAND = make_hand({"index": True, "middle": True, "ring": True, "pinky": True}, True)
#: "鼠标手"：四指伸直、拇指贴边、手指基本平行 —— 这就是误触苍的来源
MOUSE_HAND = make_hand({"index": True, "middle": True, "ring": True, "pinky": True},
                       thumb_extended=False, fan_scale=0.0)

CASES = [
    ("握拳", make_hand({}, thumb_extended=False), G.FIST),
    ("张掌", OPEN_HAND, G.OPEN_PALM),
    ("剪刀手", make_hand({"index": True, "middle": True}, False), G.VICTORY),
    ("三指", make_hand({"index": True, "middle": True, "ring": True}, False), G.THREE),
    ("摇滚", make_hand({"index": True, "pinky": True}, False), G.ROCK),
    ("食指", make_hand({"index": True}, False), G.POINT),
    ("竖拇指", make_hand({}, True), G.THUMB_UP),
    ("捏合", _pinch_hand(), G.PINCH),
    # 误触场景：拇指不张开的四指伸直，不能再判成张掌
    ("鼠标手", MOUSE_HAND, G.NONE),
]

#: 上面这些"正常手势"都应该有足够高的裕度，否则说明阈值贴着边界
MIN_EXPECTED_MARGIN = 0.35


def _candidate(index: int, lms: list[LM], handedness: str = "Right") -> G.HandCandidate:
    feats = G.extract_features(lms)
    return G.HandCandidate(index, lms, feats, handedness, 0.9)


def main() -> int:
    failures = 0

    print("== 分类 ==")
    for name, lms, expected in CASES:
        got, margin, feats = G.classify(lms)
        ok = got == expected
        failures += 0 if ok else 1
        print(f"{'OK ' if ok else 'FAIL'}  {name:<6} 期望 {expected:<10} 实际 {got:<10} "
              f"裕度 {margin:.2f} | {feats.describe()}")

    print("\n== 裕度 ==")
    for name, lms, expected in CASES:
        if expected == G.NONE:
            continue
        got, margin, _ = G.classify(lms)
        ok = got == expected and margin >= MIN_EXPECTED_MARGIN
        failures += 0 if ok else 1
        print(f"{'OK ' if ok else 'FAIL'}  {name:<6} 裕度 {margin:.2f} >= {MIN_EXPECTED_MARGIN}")

    # 恰好压在阈值上的姿势，裕度必须很低
    near = replace(G.DEFAULT_THRESHOLDS, finger_angle=177.0)
    got, margin, _ = G.classify(OPEN_HAND, near)
    ok = got == G.OPEN_PALM and margin < 0.2
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  阈值贴着实际角度时裕度 {margin:.2f} < 0.20（期望被 minConfidence 挡掉）")

    print("\n== 张掌的两个可选加严 ==")
    parallel_thumb = make_hand({"index": True, "middle": True, "ring": True, "pinky": True},
                               thumb_extended=True, fan_scale=0.0)
    got, _, _ = G.classify(parallel_thumb)
    ok = got == G.OPEN_PALM
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  拇指张开但手指并拢，默认仍算张掌（实际 {got}）")

    fan_on = replace(G.DEFAULT_THRESHOLDS, open_fan_angle=12.0)
    got, _, _ = G.classify(parallel_thumb, fan_on)
    ok = got == G.NONE
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  打开扇形判据后同一只手被拒（实际 {got}）")

    relaxed = replace(G.DEFAULT_THRESHOLDS, open_requires_thumb=False)
    got, _, _ = G.classify(MOUSE_HAND, relaxed)
    ok = got == G.OPEN_PALM
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  关掉拇指判据后鼠标手复现误判（实际 {got}）")

    print("\n== 掌心朝向（手背朝镜头）==")
    back = _mirror(OPEN_HAND)
    front_nz = G.palm_normal_z(OPEN_HAND)
    back_nz = G.palm_normal_z(back)
    ok = front_nz > 0.8 and back_nz < -0.8
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  法线符号随正反面翻转（掌心 {front_nz:+.2f} / 手背 {back_nz:+.2f}）")

    ok = G.palm_facing(front_nz, "Left") > 0 and G.palm_facing(front_nz, "Right") < 0
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  facing 按左右手翻符号（Left {G.palm_facing(front_nz, 'Left'):+.2f} / "
          f"Right {G.palm_facing(front_nz, 'Right'):+.2f}）")

    got, _, feats = G.classify(back, handedness="Left")
    ok = got == G.NONE
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  手背五根手指（左手标签）不再算张掌（实际 {got}）")

    got, _, _ = G.classify(back, handedness="Right")
    ok = got == G.OPEN_PALM
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  同一张图标成右手时仍算张掌（镜像歧义只能靠标签消，实际 {got}）")

    got, _, _ = G.classify(OPEN_HAND, handedness="Left")
    ok = got == G.OPEN_PALM
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  掌心朝镜头照常触发（实际 {got}）")

    no_palm = replace(G.DEFAULT_THRESHOLDS, require_palm=False)
    got, _, _ = G.classify(back, no_palm, "Left")
    ok = got == G.OPEN_PALM
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  关掉掌心判据后手背复现误判（实际 {got}）")

    forced = replace(G.DEFAULT_THRESHOLDS, palm_sign="negative")
    got, _, _ = G.classify(back, forced, "Left")
    ok = got == G.OPEN_PALM
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  --palm-sign negative 时手背被当成掌心（实际 {got}）")

    print("\n== 选手 ==")
    raised = _candidate(0, OPEN_HAND)                      # 手腕 y=0.86
    mouse = _candidate(1, MOUSE_HAND)                      # 也在 0.86，但更"大"
    lower = _candidate(2, _shift(MOUSE_HAND, dx=-0.25, dy=0.08))
    big = _candidate(3, _scale(MOUSE_HAND, 1.6))

    picked = G.select_hand([lower, raised])
    ok = picked is raised
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  highest：两只手都够得着时挑靠上的（拿到 #{picked.index if picked else None}）")

    picked = G.select_hand([raised, lower], policy="first")
    ok = picked is raised
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  first：按 MediaPipe 顺序（拿到 #{picked.index if picked else None}）")

    picked = G.select_hand([raised, big], policy="largest")
    ok = picked is big
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  largest：挑手掌最大的（拿到 #{picked.index if picked else None}）")

    picked = G.select_hand([lower], zone_bottom=0.90)
    ok = picked is None
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  激活区：手腕在 0.90 以下被丢弃（拿到 {picked}）")

    picked = G.select_hand([_candidate(0, _scale(OPEN_HAND, 0.1))], min_palm=0.05)
    ok = picked is None
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  最小手掌：太远的手被丢弃（拿到 {picked}）")

    print("\n== 平滑器 ==")
    stab = G.GestureStabilizer(window=6, min_votes=4)
    changes = []
    for frame in ["FIST", "FIST", "POINT", "FIST", "FIST", "FIST", "FIST", "FIST"]:
        out = stab.update(frame, 0.8)
        if out:
            changes.append(out)
    ok = changes == ["FIST"]
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  抖动不误触发 期望 ['FIST'] 实际 {changes}")

    stab = G.GestureStabilizer(window=6, min_votes=4)
    for frame in ["FIST"] * 4:
        stab.update(frame, 0.9)
    ok = abs(stab.margin - 0.9) < 1e-6
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  裕度跟着确认结果走 期望 0.90 实际 {stab.margin:.2f}")

    print("\n全部通过" if failures == 0 else f"\n{failures} 个用例失败")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
