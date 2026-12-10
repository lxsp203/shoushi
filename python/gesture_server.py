"""
gesture_server.py -- 摄像头 + MediaPipe Hands -> 手势名 -> TCP 广播给 Minecraft mod。

协议（一行一个 JSON，UTF-8，以 \\n 结尾）:
    {"g": "FIST", "c": 0.86, "m": 0.72, "h": 1, "p": [0.51, 0.62], "pv": 1, "ts": 1234.5}
      g  手势名（见 gestures.GESTURES）
      c  置信度 0~1（滑动窗口里的投票比例）
      m  裕度 0~1（这个手势离各条阈值有多远；越接近阈值越小）
      h  是否检测到手 (0/1)
      p  选中那只手的掌心归一化坐标 [x, y]（开 --view-steer 时每帧都发）
      pv 预览窗口现在是显示(1)还是隐藏(0) —— 游戏端据此决定按 J 时该往哪边切
      ts 采集时间戳（秒，仅调试用）

反向（游戏端 -> 服务端，同样一行一个 JSON）：
    {"cmd": "preview", "on": false}      开/关预览窗口

Minecraft 端的 Forge mod 作为 TCP 客户端连接 127.0.0.1:8765，所以这里不需要
任何 WebSocket 库，也不会有额外依赖。

用法:
    python gesture_server.py                  # 正常跑，带预览窗口
    python gesture_server.py --no-preview     # 无窗口
    python gesture_server.py --camera 1       # 换摄像头
    python gesture_server.py --simulate       # 不用摄像头，循环发假手势（测 mod 用）
    python gesture_server.py --list-cameras   # 看看有哪些摄像头
    python gesture_server.py --record hands.jsonl   # 边跑边把手部关键点存下来

调阈值相关（都能在命令行改，不用改代码）:
    --finger-angle 150        四指伸直的 PIP 夹角下限
    --thumb-spread 0.45       拇指张开的"拇指尖到食指根 / 手掌"下限
    --no-require-thumb        张掌不再要求拇指（会复现"鼠标手"误判，仅用于对比实验）
    --fan-angle 12            张掌额外要求食指/小指张开到这个角度（0 = 关闭）
    --hand-policy highest     同时看到两只手时挑哪只：highest / largest / first
    --zone-bottom 0.92        手腕低于这个 y 的手不参与（1.0 = 不过滤）

首次运行会自动下载 hand_landmarker.task 模型（约 8 MB）到 python/models/。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path
from typing import Optional

# 内置运行时用的是 python embed 版（带 ._pth），脚本所在目录不会自动进 sys.path，
# 所以这里手动加一下，否则 import gestures 会失败。
_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import gestures as G

# 让中文在默认 cp936 控制台里也能正常显示
try:
    _probe = "手势"
    _probe.encode(sys.stdout.encoding or "utf-8")
except (UnicodeEncodeError, LookupError):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover
        pass

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)
MODEL_DIR = Path(__file__).resolve().parent / "models"
MODEL_FILE = MODEL_DIR / "hand_landmarker.task"

#: 手部骨架连线，(起点索引, 终点索引)
HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
)
FINGERTIPS = (4, 8, 12, 16, 20)

#: 预览窗口标题（同时也是 cv2 的窗口名字）
WINDOW = "Shoushi - MediaPipe Hands (Q to quit)"


# --------------------------------------------------------------------------- #
# TCP 服务端（后台线程 + 自带 event loop）
# --------------------------------------------------------------------------- #
class PreviewControl:
    """预览窗口的开关，网络线程写、画面线程读。"""

    def __init__(self, enabled: bool):
        self._lock = threading.Lock()
        self._want = bool(enabled)

    def set(self, on: bool) -> None:
        with self._lock:
            self._want = bool(on)

    def get(self) -> bool:
        with self._lock:
            return self._want


class GestureServer(threading.Thread):
    def __init__(self, host: str = "127.0.0.1", port: int = 8765, preview: bool = True):
        super().__init__(name="gesture-server", daemon=True)
        self.host = host
        self.port = port
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self._queue: Optional[asyncio.Queue] = None
        self._clients: set = set()
        self._last_message: Optional[dict] = None
        self._ready = threading.Event()
        self.error: Optional[str] = None
        # 游戏端可以用 {"cmd":"preview","on":false} 远程关掉预览窗口
        self.preview = PreviewControl(preview)

    # -- 给主线程用 -------------------------------------------------------
    def post(self, message: dict) -> None:
        """线程安全地把一条消息放进广播队列。"""
        self._last_message = message
        loop, queue = self.loop, self._queue
        if loop is None or queue is None:
            return
        try:
            loop.call_soon_threadsafe(queue.put_nowait, message)
        except RuntimeError:
            pass

    @property
    def client_count(self) -> int:
        return len(self._clients)

    def wait_ready(self, timeout: float = 5.0) -> bool:
        return self._ready.wait(timeout)

    # -- 线程主体 ---------------------------------------------------------
    def run(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self._queue = asyncio.Queue()
        try:
            self.loop.run_until_complete(self._serve())
        except OSError as exc:
            self.error = f"监听 {self.host}:{self.port} 失败: {exc}"
            self._ready.set()
        except Exception as exc:  # pragma: no cover
            self.error = repr(exc)
            self._ready.set()

    async def _serve(self) -> None:
        # 同时听 IPv4 和 IPv6 的回环地址。
        # 原因：某些启动器 / ForgeGradle 会给 JVM 加 -Djava.net.preferIPv6Addresses=system，
        # 这时 Java 的 getLoopbackAddress() 会返回 ::1，只监听 127.0.0.1 的话就永远连不上。
        hosts = [self.host]
        if self.host in ("127.0.0.1", "localhost"):
            hosts.append("::1")

        servers = []
        for host in hosts:
            try:
                servers.append(await asyncio.start_server(self._handle_client, host, self.port))
            except OSError as exc:
                if not servers:
                    raise
                print(f"[net] 跳过 {host}（不影响使用）: {exc}")

        self._ready.set()
        tasks = [asyncio.ensure_future(server.serve_forever()) for server in servers]
        try:
            await asyncio.gather(*tasks, self._broadcast_loop())
        finally:
            for server in servers:
                server.close()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._clients.add(writer)
        peer = writer.get_extra_info("peername")
        print(f"[net] mod 已连接 {peer}  （当前 {len(self._clients)} 个客户端）")
        if self._last_message is not None:
            try:
                writer.write(_encode(self._last_message))
                await writer.drain()
            except Exception:
                pass
        buffer = b""
        try:
            while True:
                data = await reader.read(1024)
                if not data:
                    break
                buffer += data
                while b"\n" in buffer:
                    raw, buffer = buffer.split(b"\n", 1)
                    self._handle_command(raw)
        except Exception:
            pass
        finally:
            self._clients.discard(writer)
            try:
                writer.close()
            except Exception:
                pass
            print(f"[net] 客户端断开 {peer} （剩余 {len(self._clients)} 个）")

    def _handle_command(self, raw: bytes) -> None:
        """处理游戏端发来的小命令。目前只有开/关预览窗口。"""
        text = raw.decode("utf-8", "replace").strip()
        if not text:
            return
        try:
            message = json.loads(text)
        except Exception:
            return
        if not isinstance(message, dict):
            return
        if message.get("cmd") == "preview" and "on" in message:
            on = bool(message.get("on"))
            self.preview.set(on)
            print(f"[net] 预览窗口 -> {'显示' if on else '隐藏'}")

    async def _broadcast_loop(self) -> None:
        assert self._queue is not None
        while True:
            message = await self._queue.get()
            if not self._clients:
                continue
            payload = _encode(message)
            for writer in list(self._clients):
                try:
                    writer.write(payload)
                    await writer.drain()
                except Exception:
                    self._clients.discard(writer)
                    try:
                        writer.close()
                    except Exception:
                        pass


def _encode(message: dict) -> bytes:
    return (json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


# --------------------------------------------------------------------------- #
# 模型
# --------------------------------------------------------------------------- #
def ensure_model(path: Path) -> Path:
    if path.is_file() and path.stat().st_size > 1024:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"[model] 没找到模型，正在下载 {MODEL_URL}")
    tmp = path.with_suffix(".part")
    try:
        with urllib.request.urlopen(MODEL_URL, timeout=60) as response, open(tmp, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total:
                    sys.stdout.write(f"\r[model] {done * 100 // total}% ({done // 1024} KB)")
                    sys.stdout.flush()
        print()
        tmp.replace(path)
        print(f"[model] 已保存到 {path}")
        return path
    except Exception as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass
        raise SystemExit(
            f"[model] 下载失败: {exc}\n"
            f"        请手动下载 {MODEL_URL}\n"
            f"        放到 {path}，或者用 --model 指定路径。"
        )


# --------------------------------------------------------------------------- #
# 摄像头采集 + 识别
# --------------------------------------------------------------------------- #
_VISION: dict = {}


def preload_vision() -> None:
    """在启动任何后台线程之前，先把 OpenCV / MediaPipe 这些重家伙 import 进来。

    实测：如果进程里已经有线程在跑（比如 TCP 服务那个 asyncio loop），
    第一次 `import cv2` 在某些启动方式下会卡住几十秒甚至不返回。
    放在最前面导入就完全没这个问题，代价只是启动顺序上多等一两秒。
    """
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions
    from mediapipe.tasks.python import vision

    _VISION.update(cv2=cv2, mp=mp, BaseOptions=BaseOptions, vision=vision)


def _open_preview(cv2, args: argparse.Namespace) -> bool:
    """建预览窗口（置顶）。显示不了就返回 False，不影响识别。"""
    try:
        cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
        pw = max(240, int(args.width * args.preview_scale))
        ph = max(180, int(args.height * args.preview_scale))
        cv2.resizeWindow(WINDOW, pw, ph)
        # 置顶，免得被游戏窗口挡住
        cv2.setWindowProperty(WINDOW, cv2.WND_PROP_TOPMOST, 1)
        print(f"[cam] 预览窗口 {pw}x{ph}（置顶），按 Q 只隐藏画面、识别继续跑")
        return True
    except (AttributeError, cv2.error) as exc:
        print(f"[cam] 这份 OpenCV 显示不了窗口，预览关掉: {exc}")
        return False


def _thresholds(args: argparse.Namespace) -> "G.Thresholds":
    """把命令行参数拼成分类器用的 Thresholds。"""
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
        thumb_angle=args.thumb_angle,
        thumb_angle_span=base.thumb_angle_span,
        thumb_spread=args.thumb_spread,
        thumb_span=args.thumb_span,
        pinch_ratio=args.pinch_ratio,
        pinch_span=base.pinch_span,
        pinch_reach=args.pinch_reach,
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


def _hand_line(candidate, thresholds) -> str:
    """一行里同时给出原始法线 nz 和"朝镜头为正"的 facing，方便校准。"""
    facing = G.palm_facing(candidate.features.face, candidate.handedness, thresholds)
    return f"{candidate.describe()} facing={facing:+.2f}"


def run_camera(args: argparse.Namespace, server: GestureServer) -> None:
    if not _VISION:
        preload_vision()
    cv2 = _VISION["cv2"]
    mp = _VISION["mp"]
    BaseOptions = _VISION["BaseOptions"]
    vision = _VISION["vision"]

    model_path = ensure_model(Path(args.model) if args.model else MODEL_FILE)

    print(f"[cam] 加载模型 {model_path.name} ...")
    options = vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        # 2 只手：鼠标手和举起的手经常同时入镜，只认 1 只的话会被 MediaPipe
        # 按置信度随便挑一只 —— 那正是"鼠标手被认成张掌"的来源之一。
        num_hands=args.num_hands,
        min_hand_detection_confidence=args.min_confidence,
        min_hand_presence_confidence=args.min_confidence,
        min_tracking_confidence=0.6,
    )
    detector = vision.HandLandmarker.create_from_options(options)
    print("[cam] 模型就绪，正在打开摄像头 ...")

    backends = [cv2.CAP_DSHOW, cv2.CAP_ANY] if sys.platform == "win32" else [cv2.CAP_ANY]
    cap = None
    for backend in backends:
        candidate = cv2.VideoCapture(args.camera, backend)
        if candidate.isOpened():
            cap = candidate
            break
        candidate.release()
    if cap is None:
        print(f"[cam] 打不开摄像头 {args.camera}。"
              f"先用 --list-cameras 看看有哪些，或者关掉占用摄像头的软件。")
        detector.close()
        return

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    cap.set(cv2.CAP_PROP_FPS, 30)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    print(f"[cam] 摄像头 {args.camera} 已打开  {args.width}x{args.height}")

    show_preview = server.preview.get()
    if show_preview:
        show_preview = _open_preview(cv2, args)

    print(f"[net] 等待 mod 连接 127.0.0.1:{args.port} ...")

    thresholds = _thresholds(args)
    print(f"[hand] 策略={args.hand_policy}  最多 {args.num_hands} 只手  "
          f"激活区 y<={args.zone_bottom:.2f}  最小手掌={args.min_palm:.3f}")
    print(f"[thr] {thresholds}")

    stabilizer = G.GestureStabilizer(window=args.window, min_votes=args.votes)
    record = None
    if args.record:
        record = open(args.record, "w", encoding="utf-8", newline="\n")
        print(f"[rec] 手部关键点正在写入 {args.record}")
    started = time.monotonic()
    last_ts_ms = -1
    last_sent = 0.0
    last_hand_log = ""
    last_preview_attempt = 0.0
    # 特征层中值平滑用的小窗口（换手会清空）
    history = deque(maxlen=max(1, args.smooth_frames))
    hand_key = None
    prev_lms = None
    prev_palm = 0.0
    # 无量/茈 的"稳定保持"计时：这两个复杂手势只有在当前结果上连续保持
    # complex_hold_ms 才发给 mod，短促的过渡/误判会被这里挡掉。
    complex_gesture = G.NONE
    complex_since = started
    last_report = G.NONE
    last_report_at = started
    fps_window: deque = deque(maxlen=30)

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                print("[cam] 读帧失败，摄像头可能被拔掉了。")
                break

            if args.mirror:
                frame = cv2.flip(frame, 1)

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

            ts_ms = int((time.monotonic() - started) * 1000)
            if ts_ms <= last_ts_ms:
                ts_ms = last_ts_ms + 1
            last_ts_ms = ts_ms

            result = detector.detect_for_video(mp_image, ts_ms)

            now = time.monotonic()
            fps_window.append(now)

            # 画面里的每一只手都先算特征，再由 select_hand 挑出"做手势的那只"
            candidates = []
            for index, landmarks in enumerate(result.hand_landmarks or []):
                handedness, score = "?", 0.0
                if result.handedness and index < len(result.handedness):
                    entry = result.handedness[index]
                    if entry:
                        handedness = entry[0].category_name or "?"
                        score = float(getattr(entry[0], "score", 0.0) or 0.0)
                candidates.append(G.HandCandidate(
                    index, landmarks, G.extract_features(landmarks, thresholds),
                    handedness, score))

            pick = G.select_hand(candidates, args.hand_policy,
                                 args.zone_bottom, args.min_palm)

            # 手的运动量：21 个关键点的平均位移 / 手掌尺寸 / 帧。
            # 真实按住时中位 0.02~0.03，过渡动作 0.06+；用一道"手在动就不算手势"
            # 的门把过渡帧（张开手、换姿势）挡掉，稳定按住时才让分类结果进投票。
            motion = 0.0
            if pick is not None and prev_lms is not None and prev_palm > 1e-9:
                motion = sum(G._dist(a, b) for a, b in zip(pick.landmarks, prev_lms)) \
                    / 21.0 / prev_palm
            prev_lms = pick.landmarks if pick is not None else None
            prev_palm = pick.features.palm if pick is not None else 0.0

            gesture, margin, features_text, handed = G.NONE, 0.0, "", "?"
            position = None
            facing = 0.0
            if pick is not None:
                # 特征层中值平滑：换手就清空，避免把两只手的特征混在一起
                key = (pick.index, pick.handedness)
                if key != hand_key:
                    history.clear()
                    hand_key = key
                history.append(pick.features)
                handed = pick.handedness
                position = G.palm_center(pick.landmarks)
                if args.max_motion > 0.0 and motion > args.max_motion:
                    # 手还在动：普通手势这一帧不算，清平滑历史等停稳。
                    # 但 PURPLE / VOID 是“按住”的复杂手势：轻轻挪一下就把历史清掉、
                    # 逼成 NONE，会让已经放出去的技能断掉。按住期间保留历史继续分类，
                    # 由稳定器（6/8 帧）决定要不要真的换手势。
                    if stabilizer.current in (G.PURPLE, G.VOID):
                        feats = G.smooth_features(history, thresholds)
                        gesture, margin, _ = G.classify_features(feats, handed, thresholds)
                        features_text = feats.describe()
                        facing = G.palm_facing(feats.face, handed, thresholds)
                    else:
                        history.clear()
                        features_text = "moving"
                        facing = G.palm_facing(pick.features.face, handed, thresholds)
                else:
                    feats = G.smooth_features(history, thresholds)
                    gesture, margin, _ = G.classify_features(feats, handed, thresholds)
                    features_text = feats.describe()
                    facing = G.palm_facing(feats.face, handed, thresholds)
            else:
                hand_key = None
                history.clear()

            # 一进画面 / 换手就打一行，方便肉眼确认"它到底在看哪只手、是正还是反"
            hand_log = " | ".join(_hand_line(c, thresholds) for c in candidates) or "（没有手）"
            if hand_log != last_hand_log:
                picked = "无" if pick is None else f"#{pick.index}"
                print(f"[hand] 看到 {len(candidates)} 只手，选中 {picked}: {hand_log}")
                last_hand_log = hand_log

            changed = stabilizer.update(gesture, margin)
            confidence = stabilizer.confidence

            if changed is not None:
                print(f"[gesture] {changed:<10} {G.GESTURE_LABELS.get(changed, '')}"
                      f"  conf={confidence:.2f} margin={stabilizer.margin:.2f} hand={handed}")
                last_sent = 0.0  # 变化时立即发送

            # 无量/茈 必须稳定保持一会儿才报给 mod；其余手势原样。
            current = stabilizer.current
            if current in (G.VOID, G.PURPLE):
                if current != complex_gesture:
                    complex_gesture = current
                    complex_since = now
            else:
                complex_gesture = current
                complex_since = now
            report = current
            if current in (G.VOID, G.PURPLE) \
                    and (now - complex_since) * 1000.0 < args.complex_hold_ms:
                report = G.NONE
            # 已经报出去的茈/无量，允许短暂抖动：400ms 内 report 先保持，
            # 避免“稍微动一下”就 STOP；超过 400ms 才真的松开。
            if report == G.NONE and last_report in (G.VOID, G.PURPLE) \
                    and (now - last_report_at) * 1000.0 < args.complex_release_ms:
                report = last_report
            if report != last_report:
                last_report = report
                last_report_at = now
                last_sent = 0.0  # 保持结束/开始也要立刻发

            # 开着手控视角时每帧都发（转向要 30Hz 才跟手）；否则变化时立刻发、
            # 平时每 0.5 秒发一次心跳，让 mod 知道连接还活着。
            if args.view_steer or now - last_sent >= 0.5:
                held = report == current and current in (G.VOID, G.PURPLE)
                message = {
                    "g": report,
                    "c": round(confidence if report == current else 0.0, 3),
                    "m": round(stabilizer.margin if report == current else 0.0, 3),
                    "h": 1 if pick is not None else 0,
                    "pv": 1 if server.preview.get() else 0,
                    "ts": round(now - started, 3),
                }
                if held:
                    message["hold"] = round((now - complex_since) * 1000.0)
                if position is not None:
                    message["p"] = [round(position[0], 4), round(position[1], 4)]
                server.post(message)
                last_sent = now

            if record is not None:
                record.write(json.dumps({
                    "ts": round(now - started, 3),
                    "hands": [
                        {"h": c.handedness, "s": round(c.score, 3),
                         "lm": [[round(p.x, 5), round(p.y, 5),
                                 round(float(getattr(p, "z", 0.0) or 0.0), 5)]
                                for p in c.landmarks]}
                        for c in candidates
                    ],
                    "pick": None if pick is None else pick.index,
                    "g": gesture, "m": round(margin, 3),
                    "p": None if position is None else [round(position[0], 4),
                                                        round(position[1], 4)],
                }, ensure_ascii=False) + "\n")
                record.flush()

            # 游戏端按 J、或在窗口上点 X / 按 Q，都会改这个状态。
            # 建窗口失败时最多一秒重试一次，免得刷屏。
            want_preview = server.preview.get()
            if want_preview != show_preview and now - last_preview_attempt >= 1.0:
                last_preview_attempt = now
                if want_preview:
                    show_preview = _open_preview(cv2, args)
                else:
                    show_preview = False
                    try:
                        cv2.destroyAllWindows()
                    except Exception:
                        pass

            if show_preview:
                for candidate in candidates:
                    _draw_hand(cv2, frame, candidate.landmarks,
                               highlight=pick is not None and candidate.index == pick.index)
                fps = 0.0
                if len(fps_window) >= 2:
                    fps = (len(fps_window) - 1) / max(1e-6, fps_window[-1] - fps_window[0])
                _draw_overlay(cv2, frame, stabilizer.current, confidence, stabilizer.margin, fps,
                              server.client_count, handed, features_text, len(candidates), facing)
                cv2.imshow(WINDOW, frame)
                if (cv2.waitKey(1) & 0xFF) in (ord("q"), ord("Q"), 27):
                    # 按 Q / ESC：隐藏画面，识别继续跑
                    print("[cam] 预览已隐藏，手势识别继续（游戏里按 J 可再打开）")
                    server.preview.set(False)
                    show_preview = False
                    try:
                        cv2.destroyAllWindows()
                    except Exception:
                        pass
                else:
                    try:
                        closed = cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1
                    except cv2.error:
                        closed = True
                    if closed:
                        # 点 X 关窗口：就让它关着。以前这里会直接退出（把整个手势服务
                        # 一起带走），后来改成自动重开（又变成关不掉），现在终于对了。
                        print("[cam] 预览已关闭，手势识别继续（游戏里按 J 可再打开）")
                        server.preview.set(False)
                        show_preview = False
                        try:
                            cv2.destroyAllWindows()
                        except Exception:
                            pass
    except KeyboardInterrupt:
        print("\n[cam] 收到 Ctrl+C，退出。")
    finally:
        if record is not None:
            record.close()
        detector.close()
        cap.release()
        if show_preview:
            try:
                cv2.destroyAllWindows()
            except Exception:
                pass


def _draw_hand(cv2, frame, landmarks, highlight: bool = True) -> None:
    height, width = frame.shape[:2]
    points = [(int(lm.x * width), int(lm.y * height)) for lm in landmarks]
    line = (0, 200, 90) if highlight else (90, 90, 90)
    for start, end in HAND_CONNECTIONS:
        cv2.line(frame, points[start], points[end], line, 2, cv2.LINE_AA)
    for index, point in enumerate(points):
        radius = 6 if index in FINGERTIPS else 4
        if highlight:
            color = (60, 220, 255) if index in FINGERTIPS else (255, 255, 255)
        else:
            color = (120, 120, 120)
        cv2.circle(frame, point, radius, color, -1, cv2.LINE_AA)


def _draw_overlay(cv2, frame, gesture: str, confidence: float, margin: float, fps: float,
                  clients: int, handed: str, features_text: str, hands: int,
                  facing: float = 0.0) -> None:
    height, width = frame.shape[:2]
    label = f"{gesture}  {G.GESTURE_LABELS.get(gesture, '')}"
    color = (0, 220, 120) if gesture != G.NONE else (110, 110, 110)

    cv2.rectangle(frame, (0, 0), (width, 74), (28, 28, 28), -1)
    cv2.putText(frame, label, (12, 34), cv2.FONT_HERSHEY_DUPLEX, 0.9, color, 2, cv2.LINE_AA)
    cv2.putText(frame,
                f"conf {confidence:.2f}  margin {margin:.2f}  fps {fps:4.1f}  "
                f"mod {clients}  hands {hands} {handed}",
                (12, 62), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1, cv2.LINE_AA)
    # facing > 0 = 掌心朝镜头，< 0 = 手背朝镜头。调"手背误触"时盯这个数。
    face_color = (120, 220, 120) if facing > 0 else ((90, 160, 255) if facing < -0.2
                                                     else (170, 170, 170))
    cv2.putText(frame, f"face {facing:+.2f}", (width - 118, 62),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, face_color, 1, cv2.LINE_AA)
    if features_text:
        cv2.putText(frame, features_text, (12, height - 12),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, (160, 160, 160), 1, cv2.LINE_AA)


# --------------------------------------------------------------------------- #
# --simulate：不开摄像头，循环切手势，用来验证 mod 端
# --------------------------------------------------------------------------- #
def run_simulate(args: argparse.Namespace, server: GestureServer) -> None:
    demo = [G.NONE, G.FIST, G.NONE, G.OPEN_PALM, G.NONE, G.POINT, G.NONE,
            G.VICTORY, G.NONE, G.THUMB_UP, G.NONE, G.PINCH, G.NONE, G.ROCK]
    print("[sim] 模拟模式：每 2 秒切一个手势。Ctrl+C 退出。")
    index = 0
    try:
        while True:
            gesture = demo[index % len(demo)]
            index += 1
            print(f"[sim] -> {gesture}  {G.GESTURE_LABELS.get(gesture, '')}")
            server.post({"g": gesture, "c": 1.0,
                         "h": 0 if gesture == G.NONE else 1, "ts": time.monotonic()})
            time.sleep(2.0)
    except KeyboardInterrupt:
        print("\n[sim] 退出")


def _install_parent_watchdog(parent_pid: int) -> None:
    """父进程（Minecraft）一退出，我们就跟着退出。

    ⚠️ 不能用"读 stdin 等 EOF"那种写法：在 Windows 上，线程里阻塞读管道会一直占着 GIL，
    把整个解释器冻住 —— 实测 `import cv2` 会直接卡死，进程还活着但什么都不干。
    所以这里改用 kernel32 的 WaitForSingleObject，ctypes 调用期间是释放 GIL 的。
    """
    if os.name != "nt" or not parent_pid:
        return
    try:
        import ctypes

        SYNCHRONIZE = 0x00100000
        INFINITE = 0xFFFFFFFF
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        handle = kernel32.OpenProcess(SYNCHRONIZE, False, int(parent_pid))
        if not handle:
            return  # 拿不到句柄就算了，靠 JVM 的 shutdown hook 兜底

        def watch() -> None:
            try:
                kernel32.WaitForSingleObject(ctypes.c_void_p(handle), INFINITE)
            except Exception:
                pass
            os._exit(0)

        threading.Thread(target=watch, name="parent-watchdog", daemon=True).start()
        print(f"[net] 已挂上父进程看门狗 pid={parent_pid}")
    except Exception as exc:  # pragma: no cover
        print(f"[net] 看门狗安装失败（不影响使用）: {exc}")


def list_cameras() -> int:
    import cv2

    found = []
    for index in range(6):
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
        if cap.isOpened():
            found.append(index)
        cap.release()
    print(f"可用摄像头: {found if found else '（一个都没找到）'}")
    return 0 if found else 1


# --------------------------------------------------------------------------- #
def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="MediaPipe 手势 -> Minecraft TCP 广播",
                                     allow_abbrev=False)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--model", default=None, help="自定义 hand_landmarker.task 路径")
    parser.add_argument("--min-confidence", type=float, default=0.6, help="MediaPipe 检测阈值")
    parser.add_argument("--window", type=int, default=8, help="平滑窗口帧数")
    parser.add_argument("--votes", type=int, default=6, help="窗口内需要多少票才确认")
    parser.add_argument("--smooth-frames", type=int, default=3, choices=range(1, 10),
                        metavar="1-9",
                        help="特征层中值平滑的帧数（1 = 关闭）。这是最近才加的一层，"
                             "压掉单帧抖动，比事后投票更早生效")

    # --- 选手（画面里有两只手时挑哪只）------------------------------------
    hand = parser.add_argument_group("选手机制")
    hand.add_argument("--num-hands", type=int, default=2, choices=(1, 2),
                      help="让 MediaPipe 最多跟踪几只手（默认 2；只认 1 只时会被鼠标手抢走）")
    hand.add_argument("--hand-policy", default="highest", choices=G.HAND_POLICIES,
                      help="多只手时挑哪只：highest=手腕最高 / largest=手掌最大 / first=第 0 只")
    hand.add_argument("--zone-bottom", type=float, default=0.92,
                      help="手腕 y 超过这个值的手不参与（1.0 = 不过滤）")
    hand.add_argument("--min-palm", type=float, default=0.03,
                      help="手掌尺寸小于这个值的手不参与（太远）")

    # --- 分类阈值（全部可调，不用改代码）----------------------------------
    thr = parser.add_argument_group("分类阈值")
    thr.add_argument("--finger-angle", type=float, default=G.DEFAULT_THRESHOLDS.finger_angle,
                     help="四指伸直的 PIP 夹角下限")
    thr.add_argument("--finger-span", type=float, default=G.DEFAULT_THRESHOLDS.finger_span,
                     help="裕度跨度：超过阈值多少才算 1.0 信心")
    thr.add_argument("--curl-straight", type=float,
                     default=G.DEFAULT_THRESHOLDS.curl_straight,
                     help="弦长比超过它才算这根手指是直的（伸直≈1.0，蜷起≈0.45）")
    thr.add_argument("--curl-curled", type=float,
                     default=G.DEFAULT_THRESHOLDS.curl_curled,
                     help="弦长比低于它就一定不算伸直（硬门槛）")
    thr.add_argument("--align-min", type=float, default=G.DEFAULT_THRESHOLDS.align_min,
                     help="指尖方向与掌轴的余弦下限（伸出≈+1，蜷回掌心≈-0.7）")
    thr.add_argument("--open-span", type=float, default=G.DEFAULT_THRESHOLDS.open_span,
                     help="张掌要求的五指张开度（拇尖-小指尖 / 手掌，张开≈1.5）")
    thr.add_argument("--thumb-angle", type=float, default=G.DEFAULT_THRESHOLDS.thumb_angle,
                     help="拇指伸直的 IP 夹角下限")
    thr.add_argument("--thumb-spread", type=float, default=G.DEFAULT_THRESHOLDS.thumb_spread,
                     help="拇指张开的（拇指尖到食指根 / 手掌）下限")
    thr.add_argument("--thumb-span", type=float, default=G.DEFAULT_THRESHOLDS.thumb_span,
                     help="拇指张开判据的裕度跨度")
    thr.add_argument("--pinch-ratio", type=float, default=G.DEFAULT_THRESHOLDS.pinch_ratio,
                     help="捏合的（拇指尖到食指尖 / 手掌）上限")
    thr.add_argument("--pinch-reach", type=float, default=G.DEFAULT_THRESHOLDS.pinch_reach,
                     help="捏合还要求（食指尖到腕 / 手掌）大于这个值")
    thr.add_argument("--fan-angle", type=float, default=G.DEFAULT_THRESHOLDS.open_fan_angle,
                     help="张掌额外要求食指/小指张开到这个角度（0 = 关闭）")
    thr.add_argument("--void-spread", type=float, default=G.DEFAULT_THRESHOLDS.void_max_spread,
                     help="无量空处的食指/中指夹角上限（度）。超过就算剪刀手")
    thr.add_argument("--void-gap", type=float, default=G.DEFAULT_THRESHOLDS.void_gap,
                     help="无量空处的两指尖间距上限（/手掌）。中指被压弯时用它兜底")
    thr.add_argument("--void-thumb-max", type=float,
                     default=G.DEFAULT_THRESHOLDS.void_thumb_max,
                     help="无量空处的拇指张开上限（/手掌）。张太开就交给赫")
    thr.add_argument("--purple-index-max", type=float,
                     default=G.DEFAULT_THRESHOLDS.purple_index_max,
                     help="虚式·茈的食指压进掌心的角度上限（度）；越大越松")
    thr.add_argument("--purple-middle-max", type=float,
                     default=G.DEFAULT_THRESHOLDS.purple_middle_max,
                     help="虚式·茈的中指压进掌心的角度上限（度）；越大越松")
    thr.add_argument("--purple-index-curl", type=float,
                     default=G.DEFAULT_THRESHOLDS.purple_index_curl,
                     help="虚式·茈的食指弦长比舒适线（越蜷越小）")
    thr.add_argument("--purple-middle-curl", type=float,
                     default=G.DEFAULT_THRESHOLDS.purple_middle_curl,
                     help="虚式·茈的中指弦长比舒适线")
    thr.add_argument("--purple-ring-angle", type=float,
                     default=G.DEFAULT_THRESHOLDS.purple_ring_angle,
                     help="虚式·茈的无名指相对伸直角度下限（度）")
    thr.add_argument("--purple-ring-curl", type=float,
                     default=G.DEFAULT_THRESHOLDS.purple_ring_curl,
                     help="虚式·茈的无名指弦长比下限")
    thr.add_argument("--purple-pinky-angle", type=float,
                     default=G.DEFAULT_THRESHOLDS.purple_pinky_angle,
                     help="虚式·茈的小指相对伸直角度下限（度）；不要求 150")
    thr.add_argument("--purple-pinky-comfort", type=float,
                     default=G.DEFAULT_THRESHOLDS.purple_pinky_comfort,
                     help="小指裕度舒适线（度）：到这个角度才算很稳")
    thr.add_argument("--purple-pinky-curl", type=float,
                     default=G.DEFAULT_THRESHOLDS.purple_pinky_curl,
                     help="虚式·茈的小指弦长比下限")
    thr.add_argument("--purple-min-diff", type=float,
                     default=G.DEFAULT_THRESHOLDS.purple_min_diff,
                     help="无名指/小指比中指直多少度（两个差值都要超过它）")
    parser.set_defaults(require_thumb=True)
    thr.add_argument("--require-thumb", dest="require_thumb", action="store_true",
                     help="张掌必须带拇指（默认开；关掉会复现'鼠标手'误判）")
    thr.add_argument("--no-require-thumb", dest="require_thumb", action="store_false",
                     help="张掌不要求拇指（仅用于对比实验）")

    # --- 掌心朝向（手背摊开也不算手势）------------------------------------
    palm = parser.add_argument_group("掌心朝向")
    parser.set_defaults(require_palm=True)
    palm.add_argument("--require-palm", dest="require_palm", action="store_true",
                      help="摊开的手必须是掌心朝镜头（默认开）")
    palm.add_argument("--no-require-palm", dest="require_palm", action="store_false",
                      help="不管正反面（关掉会复现'手背五根手指也被认成张掌'）")
    palm.add_argument("--palm-sign", default="auto", choices=("auto", "positive", "negative"),
                      help="掌心朝镜头时法线的符号：auto 按 MediaPipe 的 Left/Right 自动定")
    palm.add_argument("--palm-min", type=float, default=G.DEFAULT_THRESHOLDS.palm_min,
                      help="|facing| 超过这个值才算确定朝里/朝外，防止侧手误杀")

    # --- 手控视角 / 录制 ---------------------------------------------------
    misc = parser.add_argument_group("手控视角与调试")
    misc.add_argument("--view-steer", action="store_true",
                      help="每帧都发掌心坐标（30Hz），给 mod 的'手控视角'用")
    misc.add_argument("--record", default=None, metavar="PATH",
                      help="把手部关键点按 JSONL 写进 PATH，用于离线调阈值")
    misc.add_argument("--max-motion", type=float, default=0.05,
                      help="手掌平均位移/手掌/帧超过它就认为手在动，这一帧不算手势（0=关闭）")
    misc.add_argument("--complex-hold-ms", type=int, default=200,
                      help="无量/茈 必须连续保持多久才发给 mod（毫秒）；短促误判会被挡掉")
    misc.add_argument("--complex-release-ms", type=int, default=400,
                      help="无量/茈 已发出后，短暂抖动时保持多久再松开（毫秒）")

    parser.add_argument("--preview", dest="preview", action="store_true",
                        help="显示摄像头预览窗口（默认开）")
    parser.add_argument("--no-preview", dest="preview", action="store_false", help="不显示预览窗口")
    parser.add_argument("--preview-scale", type=float, default=0.6,
                        help="预览窗口相对摄像头画面的缩放，默认 0.6")
    parser.add_argument("--no-mirror", dest="mirror", action="store_false", help="不左右翻转画面")
    parser.add_argument("--simulate", action="store_true", help="不用摄像头，循环发假手势")
    parser.add_argument("--list-cameras", action="store_true", help="列出可用摄像头后退出")
    parser.add_argument("--parent-pid", type=int, default=0,
                        help="mod 拉起子进程时传自己的 pid，父进程一退出我们就跟着退出")
    parser.set_defaults(preview=True, mirror=True)
    args = parser.parse_args(argv)

    if args.parent_pid:
        _install_parent_watchdog(args.parent_pid)

    if args.list_cameras:
        return list_cameras()

    if args.simulate:
        args.preview = False
    else:
        # 放在起线程之前，原因见 preload_vision 的说明
        preload_vision()

    server = GestureServer(args.host, args.port, preview=args.preview)
    server.start()
    server.wait_ready()
    if server.error:
        print(f"[net] {server.error}")
        return 1
    print(f"[net] 已监听 {args.host}:{args.port}")

    if args.simulate:
        run_simulate(args, server)
    else:
        run_camera(args, server)
    return 0


if __name__ == "__main__":
    os.environ.setdefault("GLOG_minloglevel", "2")
    raise SystemExit(main())
