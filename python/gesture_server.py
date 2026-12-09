"""
gesture_server.py -- 摄像头 + MediaPipe Hands -> 手势名 -> TCP 广播给 Minecraft mod。

协议（一行一个 JSON，UTF-8，以 \\n 结尾）:
    {"g": "FIST", "c": 0.86, "h": 1, "ts": 1234.5}
      g  手势名（见 gestures.GESTURES）
      c  置信度 0~1（滑动窗口里的投票比例）
      h  是否检测到手 (0/1)
      ts 采集时间戳（秒，仅调试用）

Minecraft 端的 Forge mod 作为 TCP 客户端连接 127.0.0.1:8765，所以这里不需要
任何 WebSocket 库，也不会有额外依赖。

用法:
    python gesture_server.py                  # 正常跑，带预览窗口
    python gesture_server.py --no-preview     # 无窗口
    python gesture_server.py --camera 1       # 换摄像头
    python gesture_server.py --simulate       # 不用摄像头，循环发假手势（测 mod 用）
    python gesture_server.py --list-cameras   # 看看有哪些摄像头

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
class GestureServer(threading.Thread):
    def __init__(self, host: str = "127.0.0.1", port: int = 8765):
        super().__init__(name="gesture-server", daemon=True)
        self.host = host
        self.port = port
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self._queue: Optional[asyncio.Queue] = None
        self._clients: set = set()
        self._last_message: Optional[dict] = None
        self._ready = threading.Event()
        self.error: Optional[str] = None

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
        try:
            while True:
                data = await reader.read(1024)
                if not data:
                    break
        except Exception:
            pass
        finally:
            self._clients.discard(writer)
            try:
                writer.close()
            except Exception:
                pass
            print(f"[net] 客户端断开 {peer} （剩余 {len(self._clients)} 个）")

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
        num_hands=1,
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

    show_preview = args.preview
    if show_preview:
        try:
            cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
            pw = max(240, int(args.width * args.preview_scale))
            ph = max(180, int(args.height * args.preview_scale))
            cv2.resizeWindow(WINDOW, pw, ph)
            # 置顶，免得被游戏窗口挡住
            cv2.setWindowProperty(WINDOW, cv2.WND_PROP_TOPMOST, 1)
            print(f"[cam] 预览窗口 {pw}x{ph}（置顶），按 Q 退出")
        except (AttributeError, cv2.error) as exc:
            print(f"[cam] 这份 OpenCV 显示不了窗口，预览关掉: {exc}")
            show_preview = False

    print(f"[net] 等待 mod 连接 127.0.0.1:{args.port} ...")

    stabilizer = G.GestureStabilizer(window=args.window, min_votes=args.votes)
    started = time.monotonic()
    last_ts_ms = -1
    last_sent = 0.0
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

            gesture = G.NONE
            features_text = ""
            handed = "?"
            landmarks = None

            if result.hand_landmarks:
                landmarks = result.hand_landmarks[0]
                gesture, _, feats = G.classify(landmarks)
                features_text = feats.describe()
                if result.handedness and result.handedness[0]:
                    handed = result.handedness[0][0].category_name or "?"

            changed = stabilizer.update(gesture)
            confidence = stabilizer.confidence

            if changed is not None:
                print(f"[gesture] {changed:<10} {G.GESTURE_LABELS.get(changed, '')}"
                      f"  conf={confidence:.2f}  hand={handed}")
                last_sent = 0.0  # 变化时立即发送

            # 变化时立刻发；平时每 0.5 秒发一次心跳，让 mod 知道连接还活着
            if now - last_sent >= 0.5:
                server.post({
                    "g": stabilizer.current,
                    "c": round(confidence, 3),
                    "h": 1 if landmarks is not None else 0,
                    "ts": round(now - started, 3),
                })
                last_sent = now

            if show_preview:
                if landmarks is not None:
                    _draw_hand(cv2, frame, landmarks)
                fps = 0.0
                if len(fps_window) >= 2:
                    fps = (len(fps_window) - 1) / max(1e-6, fps_window[-1] - fps_window[0])
                _draw_overlay(cv2, frame, stabilizer.current, confidence, fps,
                              server.client_count, handed, features_text)
                cv2.imshow(WINDOW, frame)
                if (cv2.waitKey(1) & 0xFF) in (ord("q"), ord("Q"), 27):
                    break
                try:
                    if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                        break
                except cv2.error:
                    break
    except KeyboardInterrupt:
        print("\n[cam] 收到 Ctrl+C，退出。")
    finally:
        detector.close()
        cap.release()
        if show_preview:
            try:
                cv2.destroyAllWindows()
            except Exception:
                pass


def _draw_hand(cv2, frame, landmarks) -> None:
    height, width = frame.shape[:2]
    points = [(int(lm.x * width), int(lm.y * height)) for lm in landmarks]
    for start, end in HAND_CONNECTIONS:
        cv2.line(frame, points[start], points[end], (0, 200, 90), 2, cv2.LINE_AA)
    for index, point in enumerate(points):
        radius = 6 if index in FINGERTIPS else 4
        color = (60, 220, 255) if index in FINGERTIPS else (255, 255, 255)
        cv2.circle(frame, point, radius, color, -1, cv2.LINE_AA)


def _draw_overlay(cv2, frame, gesture: str, confidence: float, fps: float,
                  clients: int, handed: str, features_text: str) -> None:
    height, width = frame.shape[:2]
    label = f"{gesture}  {G.GESTURE_LABELS.get(gesture, '')}"
    color = (0, 220, 120) if gesture != G.NONE else (110, 110, 110)

    cv2.rectangle(frame, (0, 0), (width, 74), (28, 28, 28), -1)
    cv2.putText(frame, label, (12, 34), cv2.FONT_HERSHEY_DUPLEX, 0.9, color, 2, cv2.LINE_AA)
    cv2.putText(frame,
                f"conf {confidence:.2f}   fps {fps:4.1f}   mod {clients}   hand {handed}",
                (12, 62), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (200, 200, 200), 1, cv2.LINE_AA)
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
    parser.add_argument("--window", type=int, default=6, help="平滑窗口帧数")
    parser.add_argument("--votes", type=int, default=4, help="窗口内需要多少票才确认")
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

    server = GestureServer(args.host, args.port)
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
