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
              fan_scale: float = 1.0, pair_spread: float = 0.0,
              curl_override: dict[str, float] | None = None) -> list[LM]:
    """造一只"正面手势"的手，坐标是归一化图像坐标（y 向下）。

    ``fan_scale``：手指张开程度。1 = 正常张开，0 = 四指完全平行（像搭在鼠标上）。
    ``pair_spread``：食指与中指的夹角（度）。0~8 像无量空处（两指贴合），
    25~35 是剪刀手。
    ``curl_override``：给某根手指指定 0~1 的蜷曲程度（1 = 蜷到底），
    用来模拟"弯了一半"的手指。
    """
    wrist = (0.500, 0.860)
    index_mcp = (0.445, 0.665)
    middle_mcp = (0.500, 0.650)
    ring_mcp = (0.552, 0.665)
    pinky_mcp = (0.597, 0.700)

    up = -math.pi / 2  # 手指朝上
    half = pair_spread / 2.0

    spec = {
        "index": (index_mcp, up + math.radians(-3 * fan_scale - half), (0.078, 0.047, 0.036)),
        "middle": (middle_mcp, up + math.radians(half), (0.088, 0.052, 0.039)),
        "ring": (ring_mcp, up + math.radians(3 * fan_scale), (0.080, 0.048, 0.037)),
        "pinky": (pinky_mcp, up + math.radians(8 * fan_scale), (0.062, 0.039, 0.031)),
    }

    points: list[tuple[float, float]] = [(0.0, 0.0)] * 21
    points[G.WRIST] = wrist

    for name, (mcp, base, lengths) in spec.items():
        curl = 0.0 if fingers_extended.get(name, False) else 1.0
        if curl_override and name in curl_override:
            curl = curl_override[name]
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


def _rotate(lms: list[LM], degrees: float) -> list[LM]:
    """整只手绕手腕转一个角度 —— 用于验证"判定与手的朝向无关"。"""
    w = lms[G.WRIST]
    a = math.radians(degrees)
    ca, sa = math.cos(a), math.sin(a)
    out = []
    for p in lms:
        dx, dy = p.x - w.x, p.y - w.y
        out.append(LM(w.x + dx * ca - dy * sa, w.y + dx * sa + dy * ca, p.z))
    return out


#: "真张掌"：五指全开
OPEN_HAND = make_hand({"index": True, "middle": True, "ring": True, "pinky": True}, True)
#: "鼠标手"：四指伸直、拇指贴边、手指基本平行 —— 这就是误触苍的来源
MOUSE_HAND = make_hand({"index": True, "middle": True, "ring": True, "pinky": True},
                       thumb_extended=False, fan_scale=0.0)

CASES = [
    ("握拳", make_hand({}, thumb_extended=False), G.FIST),
    ("张掌", OPEN_HAND, G.OPEN_PALM),
    ("剪刀手", make_hand({"index": True, "middle": True}, False, pair_spread=30), G.VICTORY),
    ("无量空处", make_hand({"index": True, "middle": True}, False, pair_spread=4), G.VOID),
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

    print("\n== 无量空处 vs 剪刀手 ==")
    for gap in (0, 4, 8, 12, 16, 20, 30, 40):
        lms = make_hand({"index": True, "middle": True}, False, pair_spread=gap)
        feats = G.extract_features(lms)
        expected = G.VOID if feats.spread <= G.DEFAULT_THRESHOLDS.void_max_spread else G.VICTORY
        got, margin, _ = G.classify(lms)
        ok = got == expected
        failures += 0 if ok else 1
        print(f"{'OK ' if ok else 'FAIL'}  输入夹角 {gap:2d}°  实测 {feats.spread:4.1f}°  "
              f"-> {got:<10}（期望 {expected}，裕度 {margin:.2f}）")

    # 无量空处不该被误判成"只伸食指"或"三指"
    void_hand = make_hand({"index": True, "middle": True}, False, pair_spread=2)
    got, _, _ = G.classify(void_hand)
    ok = got == G.VOID
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  交叉印不会被别的规则抢走（实际 {got}）")

    print("\n== 无量：中指被压弯/藏在食指后 ==")
    # 真实手做无量时，中指常被压在食指后面，MediaPipe 会判"没伸直"（PIP≈138°、
    # curl≈0.93），但两个指尖仍然贴在一起（gap≈0.06）。用 gap 兜底后应判 VOID。
    base = G.extract_features(OPEN_HAND)
    bent_void = replace(base,
                        extended=(False, True, False, False, False),
                        angles=(base.angles[0], base.angles[1], 138.0, 100.0, 100.0),
                        curls=(base.curls[0], base.curls[1], 0.93, 0.50, 0.50),
                        pair_gap=0.06, spread=8.0)
    got, margin, _ = G.classify_features(bent_void, "Left")
    ok = got == G.VOID and margin >= MIN_EXPECTED_MARGIN
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  中指被判弯但两指贴在一起 -> {got}（裕度 {margin:.2f}）")

    # 同样的中指弯曲，但指尖离得很远（赫：中指蜷进拳）-> 应该还是 POINT
    red = replace(bent_void, pair_gap=2.37)
    got, margin, _ = G.classify_features(red, "Left")
    ok = got == G.POINT
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  中指蜷进拳、指尖离得远 -> {got}（裕度 {margin:.2f}）")

    # 拇指张开（赫的姿势）时，就算两指贴在一起也不该算无量
    thumb_out = replace(bent_void, thumb_spread=1.98)
    got, _, _ = G.classify_features(thumb_out, "Left")
    ok = got != G.VOID
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  两指贴着但拇指张开 -> 不算无量（实际 {got}）")

    print("\n== 虚式·茈（食指和中指压进掌心）==")
    purple_hand = make_hand({"ring": True, "pinky": True}, False)
    got, margin, _ = G.classify(purple_hand)
    ok = got == G.PURPLE and margin >= MIN_EXPECTED_MARGIN
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  食指/中指蜷、无名/小指伸直 -> {got}（裕度 {margin:.2f}）")

    # A 手型（压进掌心）：真实 7:50 那次成功触发的数据
    pressed = replace(base,
                      extended=(False, False, False, True, True),
                      angles=(base.angles[0], 8.0, 4.0, 151.0, 174.0),
                      curls=(base.curls[0], 0.65, 0.69, 0.96, 0.99),
                      thumb_spread=0.92, pinch_ratio=0.34)
    got, margin, _ = G.classify_features(pressed, "Left")
    ok = got == G.PURPLE and margin >= MIN_EXPECTED_MARGIN
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  食指/中指压进掌心（a1=8/a2=4）-> {got}（裕度 {margin:.2f}）")

    # B 手型（向前半弯）：真实 7:20 录像里 201s 那段，不该算茈
    half = replace(pressed,
                   angles=(base.angles[0], 119.0, 98.0, 168.0, 174.0),
                   curls=(base.curls[0], 0.92, 0.82, 0.99, 0.99),
                   thumb_spread=1.28, pinch_ratio=0.46)
    got, margin, _ = G.classify_features(half, "Left")
    ok = not (got == G.PURPLE and margin >= MIN_EXPECTED_MARGIN)
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  食指/中指向前半弯（a1=119/a2=98）-> {got}（裕度 {margin:.2f}，不算茈）")

    # 无名/小指“不是特别直”：a3=135/a4=140，但比中指明显直，仍应算茈
    relaxed = replace(pressed,
                      angles=(base.angles[0], 8.0, 4.0, 135.0, 140.0),
                      curls=(base.curls[0], 0.65, 0.69, 0.90, 0.90))
    got, margin, _ = G.classify_features(relaxed, "Left")
    ok = got == G.PURPLE and margin >= MIN_EXPECTED_MARGIN
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  无名/小指只到 135/140 度 -> {got}（裕度 {margin:.2f}）")

    # 握拳但小指有点直：a3 只有 20 度，差值为负，不能算茈
    fist = G.extract_features(CASES[0][1])
    fake_fist = replace(fist,
                        extended=(False, False, False, False, False),
                        angles=(fist.angles[0], 70.0, 60.0, 20.0, 130.0),
                        curls=(fist.curls[0], 0.60, 0.60, 0.40, 0.90))
    got, _, _ = G.classify_features(fake_fist, "Left")
    ok = got != G.PURPLE
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  握拳（小指略直）-> {got}（不算茈）")

    # 摇滚（食指+小指，无名指蜷）不能被茈抢走
    rock_hand = make_hand({"index": True, "pinky": True}, False)
    got, _, _ = G.classify(rock_hand)
    ok = got == G.ROCK
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  食指+小指 -> {got}（仍是摇滚，不是茈）")

    # 剪刀手不能被茈抢走
    v_hand = make_hand({"index": True, "middle": True}, True, pair_spread=30)
    got, _, _ = G.classify(v_hand)
    ok = got == G.VICTORY
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  两指张开 + 拇指张开 -> {got}（仍是剪刀手）")

    # 过渡姿势：食指还半弯着（a1=135 > 110），不能算茈
    transition = replace(base,
                         extended=(False, False, False, True, True),
                         angles=(base.angles[0], 135.0, 125.0, 160.0, 170.0),
                         curls=(base.curls[0], 0.90, 0.85, 0.98, 0.99),
                         pair_gap=0.8, spread=10.0)
    got, _, _ = G.classify_features(transition, "Left")
    ok = got != G.PURPLE
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  张开手的中途（食指 a1=135）-> {got}（不算茈）")

    # 普通握拳（ring 也蜷）不能被茈抢
    plain_fist = replace(base,
                         extended=(False, False, False, False, False),
                         angles=(base.angles[0], 60.0, 60.0, 60.0, 60.0),
                         curls=(base.curls[0], 0.40, 0.40, 0.40, 0.40),
                         thumb_index_angle=70.0, index_tip_dy=0.0)
    got, _, _ = G.classify_features(plain_fist, "Left")
    ok = got == G.FIST
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  普通握拳（ring 也蜷）-> {got}（仍是握拳）")

    # 视频版茈：食指/中指伸直并拢、拇指捏住、无名/小指伸直、手背朝镜头
    video = replace(base,
                    extended=(True, False, False, True, True),
                    angles=(base.angles[0], 139.0, 138.0, 160.0, 165.0),
                    curls=(base.curls[0], 0.96, 0.95, 1.00, 1.00),
                    pinch_ratio=0.40, thumb_spread=1.50, spread=5.0, face=-0.25)
    got, margin, _ = G.classify_features(video, "Left")
    ok = got == G.PURPLE and margin >= MIN_EXPECTED_MARGIN
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  视频版茈（手背朝镜头、拇指捏住）-> {got}（裕度 {margin:.2f}）")

    print("\n== 特征稳健性 ==")
    for name, lms, expected in (("张掌", OPEN_HAND, G.OPEN_PALM),
                                ("握拳", CASES[0][1], G.FIST),
                                ("无量", void_hand, G.VOID)):
        ok = True
        detail = []
        for deg in (0, 30, 60, 90, 135, 180):
            got, margin, _ = G.classify(_rotate(lms, deg))
            good = got == expected and margin >= 0.5
            ok = ok and good
            detail.append(f"{deg}°:{got}{'' if good else '!'}")
        failures += 0 if ok else 1
        print(f"{'OK ' if ok else 'FAIL'}  {name} 绕腕旋转不变  {' '.join(detail)}")

    ok = True
    detail = []
    for k in (0.6, 1.0, 1.6):
        got, margin, _ = G.classify(_scale(OPEN_HAND, k))
        good = got == G.OPEN_PALM and margin >= 0.5
        ok = ok and good
        detail.append(f"x{k}:{got}{'' if good else '!'}")
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  张掌缩放不变（离镜头远近）  {' '.join(detail)}")

    print("\n== 新特征是否真的更细 ==")
    # 四指只弯一半：弦长比掉到 0.9 以下 → 不该还算"伸直"，更不该判成张掌。
    # （真实数据里伸直的手指稳定在 0.98 以上，所以这个门槛不会误伤。）
    sloppy = make_hand({"index": True, "middle": True, "ring": True, "pinky": True}, True,
                       curl_override={"index": 0.45, "middle": 0.45,
                                      "ring": 0.45, "pinky": 0.45})
    got, margin, feats = G.classify(sloppy)
    ok = got != G.OPEN_PALM and max(feats.curls[1:]) < G.DEFAULT_THRESHOLDS.curl_straight
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  半弯的四指不再算伸直（实际 {got}，"
          f"curl={max(feats.curls[1:]):.2f} < {G.DEFAULT_THRESHOLDS.curl_straight}）")

    # 指尖朝向：伸直时顺着掌轴（≈+1），蜷起时指向掌心（负）
    f_open = G.extract_features(OPEN_HAND)
    f_fist = G.extract_features(CASES[0][1])
    ok = (all(a > 0.9 for a in f_open.aligns[1:])
          and all(a < -0.5 for a in f_fist.aligns[1:]))
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  指尖朝向能分开伸/蜷（张掌 {f_open.aligns[1]:+.2f} / "
          f"握拳 {f_fist.aligns[1]:+.2f}）")

    # 弦长比：伸直≈1，蜷起≈0.45 —— 中间地带就是"半弯"
    ok = (min(f_open.curls[1:]) > 0.95 and max(f_fist.curls[1:]) < 0.6)
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  弦长比能分开伸/蜷（张掌 {min(f_open.curls[1:]):.2f} / "
          f"握拳 {max(f_fist.curls[1:]):.2f}）")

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

    # margin 必须每帧更新：确认时 0.1，之后姿势变稳（0.9），要能看到它升上去。
    # 旧代码只在标签变化时算一次，这里会一直停在 0.1。
    stab = G.GestureStabilizer(window=8, min_votes=6)
    for _ in range(6):
        stab.update("FIST", 0.1)
    low = stab.margin
    for _ in range(6):
        stab.update("FIST", 0.9)
    ok = stab.current == "FIST" and low < 0.2 and stab.margin > 0.5
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  裕度每帧更新（确认时 {low:.2f} -> 稳定后 {stab.margin:.2f}）")

    print("\n== 特征平滑 ==")
    noisy = [G.extract_features(OPEN_HAND) for _ in range(2)]
    outlier = G.extract_features(CASES[0][1])          # 中间插一帧"握拳"的离谱数据
    noisy.insert(1, outlier)
    smoothed = G.smooth_features(noisy)
    got, margin, _ = G.classify_features(smoothed, "Left")
    ok = got == G.OPEN_PALM
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  中值平滑吃掉单帧离群值（实际 {got}）")

    perframe = [G.classify(lms, handedness="Left")[0] for lms in
                (OPEN_HAND, CASES[0][1], OPEN_HAND)]
    ok = perframe[1] != G.OPEN_PALM
    failures += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'}  不做平滑时中间那帧会翻成 {perframe[1]}（说明平滑确实起作用）")

    print("\n全部通过" if failures == 0 else f"\n{failures} 个用例失败")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
