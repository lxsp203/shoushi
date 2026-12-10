"""
replay_hands.py -- 回放 `gesture_server.py --record` 录下来的手部关键点，离线调阈值。

为什么需要它：阈值不能靠肉眼猜。录一段真实的手部数据，然后在这个脚本里反复改
参数看结果，比"改一次代码 -> 重启服务 -> 进游戏试一次"快两个数量级。

用法:
    python tools\\replay_hands.py hands.jsonl
    python tools\\replay_hands.py hands.jsonl --thumb-spread 0.50 --fan-angle 12
    python tools\\replay_hands.py hands.jsonl --no-require-thumb        \\ 复现旧行为对比
    python tools\\replay_hands.py hands.jsonl --min-margin 0.5 --hand-policy largest

输出里最该看的两行：
    「被 minMargin 挡掉」   —— 现在的阈值是不是把好姿势也挡了
    「四指伸直但没算成张掌」 —— 这就是防误触真正拦下来的帧数
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

import gestures as G


@dataclass
class LM:
    x: float
    y: float
    z: float = 0.0


def _thresholds(args: argparse.Namespace) -> G.Thresholds:
    base = G.DEFAULT_THRESHOLDS
    return G.Thresholds(
        finger_angle=args.finger_angle,
        finger_span=args.finger_span,
        curl_straight=args.curl_straight,
        curl_curled=args.curl_curled,
        curl_span=base.curl_span,
        align_min=args.align_min,
        align_span=base.align_span,
        open_span=args.open_span,
        open_span_span=base.open_span_span,
        thumb_angle=base.thumb_angle,
        thumb_angle_span=base.thumb_angle_span,
        thumb_spread=args.thumb_spread,
        thumb_span=args.thumb_span,
        pinch_ratio=base.pinch_ratio,
        pinch_span=base.pinch_span,
        pinch_reach=base.pinch_reach,
        pinch_reach_span=base.pinch_reach_span,
        open_requires_thumb=args.require_thumb,
        open_fan_angle=args.fan_angle,
        open_fan_span=base.open_fan_span,
        require_palm=args.require_palm,
        palm_sign=args.palm_sign,
        palm_min=args.palm_min,
        void_max_spread=args.void_spread,
        void_span=base.void_span,
        void_gap=args.void_gap,
        void_gap_span=base.void_gap_span,
        void_thumb_max=args.void_thumb_max,
        void_thumb_span=base.void_thumb_span,
        purple_index_max=args.purple_index_max,
        purple_index_span=base.purple_index_span,
        purple_middle_max=args.purple_middle_max,
        purple_middle_span=base.purple_middle_span,
        purple_index_curl=args.purple_index_curl,
        purple_index_curl_span=base.purple_index_curl_span,
        purple_middle_curl=args.purple_middle_curl,
        purple_middle_curl_span=base.purple_middle_curl_span,
        purple_ring_angle=args.purple_ring_angle,
        purple_ring_angle_span=base.purple_ring_angle_span,
        purple_ring_curl=args.purple_ring_curl,
        purple_ring_curl_comfort=base.purple_ring_curl_comfort,
        purple_ring_curl_span=base.purple_ring_curl_span,
        purple_pinky_angle=args.purple_pinky_angle,
        purple_pinky_span=base.purple_pinky_span,
        purple_pinky_comfort=args.purple_pinky_comfort,
        purple_pinky_curl=args.purple_pinky_curl,
        purple_pinky_curl_comfort=base.purple_pinky_curl_comfort,
        purple_pinky_curl_span=base.purple_pinky_curl_span,
        purple_min_diff=args.purple_min_diff,
        purple_diff_comfort=base.purple_diff_comfort,
        purple_diff_span=base.purple_diff_span,
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="回放手部关键点，离线看分类阈值的效果",
                                     allow_abbrev=False)
    parser.add_argument("path", help="--record 产出的 JSONL")
    parser.add_argument("--finger-angle", type=float, default=G.DEFAULT_THRESHOLDS.finger_angle)
    parser.add_argument("--finger-span", type=float, default=G.DEFAULT_THRESHOLDS.finger_span)
    parser.add_argument("--curl-straight", type=float, default=G.DEFAULT_THRESHOLDS.curl_straight)
    parser.add_argument("--curl-curled", type=float, default=G.DEFAULT_THRESHOLDS.curl_curled)
    parser.add_argument("--align-min", type=float, default=G.DEFAULT_THRESHOLDS.align_min)
    parser.add_argument("--open-span", type=float, default=G.DEFAULT_THRESHOLDS.open_span)
    parser.add_argument("--thumb-spread", type=float, default=G.DEFAULT_THRESHOLDS.thumb_spread)
    parser.add_argument("--thumb-span", type=float, default=G.DEFAULT_THRESHOLDS.thumb_span)
    parser.add_argument("--fan-angle", type=float, default=G.DEFAULT_THRESHOLDS.open_fan_angle,
                        help="张掌额外要求食指/小指张开到的角度（0 = 关闭）")
    parser.set_defaults(require_thumb=True)
    parser.add_argument("--require-thumb", dest="require_thumb", action="store_true")
    parser.add_argument("--no-require-thumb", dest="require_thumb", action="store_false")
    parser.add_argument("--hand-policy", default="highest", choices=G.HAND_POLICIES)
    parser.add_argument("--zone-bottom", type=float, default=0.92)
    parser.add_argument("--min-palm", type=float, default=0.03)
    parser.add_argument("--min-margin", type=float, default=0.35,
                        help="只统计；用来看有多少帧会被 mod 端的 minMargin 挡掉")
    parser.set_defaults(require_palm=True)
    parser.add_argument("--require-palm", dest="require_palm", action="store_true",
                        help="摊开的手必须是掌心朝镜头（默认开）")
    parser.add_argument("--no-require-palm", dest="require_palm", action="store_false")
    parser.add_argument("--palm-sign", default="auto", choices=("auto", "positive", "negative"))
    parser.add_argument("--palm-min", type=float, default=G.DEFAULT_THRESHOLDS.palm_min)
    parser.add_argument("--void-spread", type=float, default=G.DEFAULT_THRESHOLDS.void_max_spread,
                        help="无量空处的食指/中指夹角上限（度）")
    parser.add_argument("--void-gap", type=float, default=G.DEFAULT_THRESHOLDS.void_gap,
                        help="无量空处的两指尖间距上限（/手掌），中指被压弯时兜底")
    parser.add_argument("--void-thumb-max", type=float,
                        default=G.DEFAULT_THRESHOLDS.void_thumb_max,
                        help="无量空处的拇指张开上限（/手掌）")
    parser.add_argument("--purple-index-max", type=float,
                        default=G.DEFAULT_THRESHOLDS.purple_index_max,
                        help="虚式·茈的食指压进掌心的角度上限（度）")
    parser.add_argument("--purple-middle-max", type=float,
                        default=G.DEFAULT_THRESHOLDS.purple_middle_max,
                        help="虚式·茈的中指压进掌心的角度上限（度）")
    parser.add_argument("--purple-index-curl", type=float,
                        default=G.DEFAULT_THRESHOLDS.purple_index_curl,
                        help="虚式·茈的食指弦长比舒适线")
    parser.add_argument("--purple-middle-curl", type=float,
                        default=G.DEFAULT_THRESHOLDS.purple_middle_curl,
                        help="虚式·茈的中指弦长比舒适线")
    parser.add_argument("--purple-ring-angle", type=float,
                        default=G.DEFAULT_THRESHOLDS.purple_ring_angle,
                        help="虚式·茈的无名指相对伸直角度下限（度）")
    parser.add_argument("--purple-ring-curl", type=float,
                        default=G.DEFAULT_THRESHOLDS.purple_ring_curl,
                        help="虚式·茈的无名指弦长比下限")
    parser.add_argument("--purple-pinky-angle", type=float,
                        default=G.DEFAULT_THRESHOLDS.purple_pinky_angle,
                        help="虚式·茈的小指相对伸直角度下限（度）")
    parser.add_argument("--purple-pinky-comfort", type=float,
                        default=G.DEFAULT_THRESHOLDS.purple_pinky_comfort,
                        help="小指裕度舒适线（度）")
    parser.add_argument("--purple-pinky-curl", type=float,
                        default=G.DEFAULT_THRESHOLDS.purple_pinky_curl,
                        help="虚式·茈的小指弦长比下限")
    parser.add_argument("--purple-min-diff", type=float,
                        default=G.DEFAULT_THRESHOLDS.purple_min_diff,
                        help="无名指/小指比中指直多少度（两个差值都要超过它）")
    parser.add_argument("--smooth", type=int, default=3, choices=range(1, 10), metavar="1-9",
                        help="特征层中值平滑帧数（和 gesture_server 的 --smooth-frames 一致）")
    args = parser.parse_args(argv)

    source = Path(args.path)
    if not source.is_file():
        print(f"找不到 {source}", file=sys.stderr)
        return 1

    thresholds = _thresholds(args)
    without_palm = replace(thresholds, require_palm=False)
    frames = 0
    with_hand = 0
    picked = 0
    two_hands = 0
    distribution: Counter = Counter()
    margins: dict[str, list[float]] = defaultdict(list)
    open_like = 0
    open_like_pass = 0
    rejected: Counter = Counter()
    palm_blocked = 0
    palm_blocked_as: Counter = Counter()
    history: deque = deque(maxlen=max(1, args.smooth))
    hand_key = None
    changes = 0
    previous = None

    with source.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            frames += 1
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue

            hands = row.get("hands") or []
            if not hands:
                continue
            with_hand += 1
            if len(hands) > 1:
                two_hands += 1

            candidates = []
            for index, hand in enumerate(hands):
                landmarks = [LM(*point) for point in hand["lm"]]
                candidates.append(G.HandCandidate(
                    index, landmarks, G.extract_features(landmarks, thresholds),
                    hand.get("h", "?"), float(hand.get("s", 0.0))))

            chosen = G.select_hand(candidates, args.hand_policy,
                                   args.zone_bottom, args.min_palm)
            if chosen is None:
                continue
            picked += 1

            key = (chosen.index, chosen.handedness)
            if key != hand_key:
                history.clear()
                hand_key = key
            history.append(chosen.features)
            smoothed = G.smooth_features(history, thresholds)
            gesture, margin, features = G.classify_features(smoothed, chosen.handedness,
                                                            thresholds)
            if gesture != previous:
                changes += 1
                previous = gesture
            distribution[gesture] += 1
            margins[gesture].append(margin)

            # 掌心朝里但被"手背朝镜头"挡掉的那部分 —— 这就是防误触真正拦下来的量
            if args.require_palm and features.count >= 2:
                facing = G.palm_facing(features.face, chosen.handedness, thresholds)
                if facing < -thresholds.palm_min:
                    palm_blocked += 1
                    palm_blocked_as[G.classify(chosen.landmarks, without_palm,
                                               chosen.handedness)[0]] += 1

            if all(features.extended[1:]):
                open_like += 1
                if gesture == G.OPEN_PALM:
                    open_like_pass += 1
            if gesture != G.NONE and margin < args.min_margin:
                rejected[gesture] += 1

    if frames == 0:
        print("文件是空的")
        return 1

    print(f"文件 {source}")
    print(f"  总帧数         {frames}")
    print(f"  画面里有手     {with_hand}  ({with_hand * 100 // max(1, frames)}%)")
    print(f"  同时两只手     {two_hands}")
    print(f"  选中一只手     {picked}")
    print(f"  手势标签切换   {changes} 次（特征平滑 {args.smooth} 帧；越少越稳）")
    print(f"  被激活区/手掌尺寸丢掉 {with_hand - picked}")
    print()

    print(f"{'手势':<12}{'帧数':>7}{'占比':>7}{'裕度均值':>9}{'裕度最小':>9}{'被 minMargin 挡':>16}")
    for gesture, count in distribution.most_common():
        values = margins[gesture]
        share = count * 100.0 / max(1, picked)
        print(f"{gesture:<12}{count:>7}{share:>6.1f}%{sum(values) / len(values):>9.2f}"
              f"{min(values):>9.2f}{rejected.get(gesture, 0):>16}")

    print()
    print(f"被 minMargin={args.min_margin:.2f} 挡掉的帧：{sum(rejected.values())}")
    print(f"被掌心朝向挡掉的帧：{palm_blocked}")
    if palm_blocked:
        detail = " / ".join(f"{g} {n}" for g, n in palm_blocked_as.most_common() if g != G.NONE)
        print(f"  它们本来会被认成：{detail or '（都是 NONE，没影响）'}")
    if open_like:
        blocked = open_like - open_like_pass
        print(f"四指伸直但没算成张掌：{blocked} / {open_like} 帧"
              f"（{blocked * 100.0 / open_like:.1f}%）—— 防误触真正拦下来的量")
    else:
        print("没有出现过'四指伸直'的帧，这段数据里应该没有张掌姿势")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
