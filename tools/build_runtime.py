"""
build_runtime.py -- 组装"单 jar"用的内置 Python 运行时，产出 mod/runtime-dist/runtime.zip

流程:
  1. 下载 python-3.11.9-embed-amd64.zip（有缓存就跳过）
  2. pip download 出 mediapipe / numpy / opencv-python-headless 的整套依赖轮子
  3. 把轮子解压进 Lib/site-packages
  4. 把 mediapipe 里 `import matplotlib` 改成可选（我们只用 cv2 画预览），再删掉 matplotlib 一整套
  5. 拷进 gestures.py / gesture_server.py / 模型
  6. 打包成 zip

用法:
    python tools/build_runtime.py
    python tools/build_runtime.py --keep-temp     # 保留 build/rt 方便排查

产出:  mod/runtime-dist/runtime.zip   (~70 MB)
然后:  cd mod && gradle standaloneJar -> build/libs/shoushi-<版本>-standalone.jar
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

PY_VERSION = "3.11.9"
PY_EMBED_URL = f"https://www.python.org/ftp/python/{PY_VERSION}/python-{PY_VERSION}-embed-amd64.zip"

#: 需要的顶层包。版本钉死是为了可复现；升级时三处一起改。
TOP_LEVEL = [
    "mediapipe==0.10.35",
    "numpy==2.4.6",
    # 完整版而不是 headless：内置模式下也要能弹出摄像头预览窗口（cv2.imshow）。
    # headless 没有 highgui，省 40 MB 但看不到画面。
    "opencv-python==5.1.0.95",
]

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)

#: 打完补丁后就用不到了，删掉能省 60 MB
PRUNE_DIRS = [
    "matplotlib", "mpl_toolkits", "PIL", "fontTools", "pip", "setuptools",
    "pkg_resources", "_distutils_hack", "contourpy", "cycler", "kiwisolver",
    "pyparsing", "tzdata", "dateutil", "__pycache__",
]
PRUNE_FILES = ["distutils-precedence.pth", "pylab.py"]

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
CACHE = BUILD / "cache"
RT = BUILD / "rt"
WHEELS = BUILD / "wheels"
OUT_DIR = ROOT / "mod" / "runtime-dist"
OUT_ZIP = OUT_DIR / "runtime.zip"


def log(message: str) -> None:
    print(f"[runtime] {message}", flush=True)


def download(url: str, dest: Path) -> Path:
    if dest.is_file() and dest.stat().st_size > 1024:
        log(f"已缓存 {dest.name}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"下载 {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as response, open(tmp, "wb") as out:
        shutil.copyfileobj(response, out)
    tmp.replace(dest)
    log(f"完成 {dest.name} ({dest.stat().st_size / 1024 / 1024:.1f} MB)")
    return dest


def fetch_wheels() -> None:
    # 每次都清空重下：目录里的旧轮子（比如上一版用的 headless OpenCV）会被一起解压，
    # 解压顺序还可能让旧的把新的覆盖掉。
    if WHEELS.exists():
        shutil.rmtree(WHEELS, ignore_errors=True)
    WHEELS.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "pip", "download",
        "--only-binary=:all:",
        "--python-version", ".".join(PY_VERSION.split(".")[:2]),
        "--implementation", "cp",
        "--platform", "win_amd64",
        "--dest", str(WHEELS),
        *TOP_LEVEL,
    ]
    log("pip download ...")
    subprocess.run(cmd, check=True)


def unpack_wheel(wheel: Path, target: Path) -> int:
    count = 0
    with zipfile.ZipFile(wheel) as archive:
        for entry in archive.infolist():
            name = entry.filename
            # 只保留包本体和 dist-info，跳过 *.data/scripts 之类的安装期产物
            if name.endswith("/"):
                continue
            if ".data/" in name:
                continue
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            count += 1
    return count


def patch_matplotlib(site_packages: Path) -> None:
    """mediapipe.tasks.python.vision 会 import drawing_utils，而它在模块级 import matplotlib。
    我们只用 cv2 画预览，把这一行改成可选，就能整包删掉 matplotlib。"""
    target = site_packages / "mediapipe" / "tasks" / "python" / "vision" / "drawing_utils.py"
    if not target.is_file():
        log(f"警告: 没找到 {target}，跳过补丁")
        return
    text = target.read_text(encoding="utf-8")
    needle = "import matplotlib.pyplot as plt"
    if needle not in text:
        log("警告: drawing_utils.py 里没有预期的 matplotlib import，跳过补丁")
        return
    replacement = (
        "try:  # shoushi: matplotlib \u4ec5\u7528\u4e8e\u53ef\u89c6\u5316\uff0c\u8fd0\u884c\u65f6\u4e0d\u9700\u8981\n"
        "    import matplotlib.pyplot as plt\n"
        "except ImportError:\n"
        "    plt = None"
    )
    # 只替换第一处模块级 import
    text = text.replace(needle, replacement, 1)
    target.write_text(text, encoding="utf-8", newline="\n")
    log("已把 matplotlib 改成可选导入")


def prune(site_packages: Path) -> None:
    for name in PRUNE_DIRS:
        shutil.rmtree(site_packages / name, ignore_errors=True)
    for name in PRUNE_FILES:
        path = site_packages / name
        if path.exists():
            path.unlink()
    # 这些包的 dist-info 也没用了
    for pattern in ("matplotlib-*", "pillow-*", "fonttools-*", "pip-*", "setuptools-*",
                    "opencv_python-*", "opencv_contrib_python-*"):
        for path in site_packages.glob(pattern):
            shutil.rmtree(path, ignore_errors=True)


def build() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    embed = download(PY_EMBED_URL, CACHE / f"python-{PY_VERSION}-embed-amd64.zip")

    if RT.exists():
        shutil.rmtree(RT)
    RT.mkdir(parents=True)

    log("解压 python embed ...")
    with zipfile.ZipFile(embed) as archive:
        archive.extractall(RT)

    # embed 版默认不加载 site-packages，要手动写 _pth
    (RT / "python311._pth").write_text(
        "python311.zip\n.\nLib\\site-packages\nimport site\n", encoding="ascii"
    )

    fetch_wheels()

    site_packages = RT / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)
    total = 0
    for wheel in sorted(WHEELS.glob("*.whl")):
        # mediapipe 会把 opencv-contrib-python 当依赖拉进来，它和 opencv-python 抢同一个 cv2/ 目录。
        # headless 版本又会把 highgui 覆盖掉，导致没有 imshow。都跳过，只留 opencv-python。
        name = wheel.name.lower()
        if name.startswith("opencv_contrib_python") or name.startswith("opencv_python_headless"):
            log(f"  跳过 {wheel.name}（用 opencv-python 代替）")
            continue
        n = unpack_wheel(wheel, site_packages)
        total += n
        log(f"  {wheel.name}: {n} 个文件")
    log(f"轮子解压完成，共 {total} 个文件")

    patch_matplotlib(site_packages)
    prune(site_packages)

    # 关键包必须在，否则打出来的 jar 一跑就崩
    for required in ("mediapipe", "cv2", "numpy"):
        if not (site_packages / required).is_dir():
            raise SystemExit(
                f"组装失败：Lib/site-packages 里没有 {required}。"
                f"多半是 build/wheels 缺轮子，删掉 build/wheels 重跑一次。"
            )

    app = RT / "app"
    (app / "models").mkdir(parents=True, exist_ok=True)
    for name in ("gestures.py", "gesture_server.py"):
        shutil.copy2(ROOT / "python" / name, app / name)

    # 语法检查：与其在游戏里发现 IndentationError，不如在这里就报出来
    log("检查脚本语法 ...")
    subprocess.run([sys.executable, "-m", "py_compile",
                    str(app / "gesture_server.py"), str(app / "gestures.py")], check=True)
    shutil.rmtree(app / "__pycache__", ignore_errors=True)

    model_src = ROOT / "python" / "models" / "hand_landmarker.task"
    if not model_src.is_file():
        download(MODEL_URL, model_src)
    shutil.copy2(model_src, app / "models" / "hand_landmarker.task")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if OUT_ZIP.exists():
        OUT_ZIP.unlink()
    log("打包 runtime.zip ...")
    started = time.time()
    count = 0
    with zipfile.ZipFile(OUT_ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for dirpath, dirnames, filenames in os.walk(RT):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for filename in filenames:
                full = Path(dirpath) / filename
                archive.write(full, full.relative_to(RT).as_posix())
                count += 1
    size_mb = OUT_ZIP.stat().st_size / 1024 / 1024
    log(f"完成: {OUT_ZIP}  ({count} 个文件, {size_mb:.1f} MB, {time.time() - started:.1f}s)")
    log("下一步: cd mod && gradle standaloneJar")


def check() -> int:
    """不重新构建，只检查现有产物能不能用。"""
    problems = []
    if not OUT_ZIP.is_file():
        problems.append(f"缺少 {OUT_ZIP}")
    else:
        with zipfile.ZipFile(OUT_ZIP) as archive:
            names = set(archive.namelist())
        for required in ("python.exe", "python311.dll", "app/gesture_server.py",
                         "app/gestures.py", "app/models/hand_landmarker.task",
                         "Lib/site-packages/mediapipe/__init__.py"):
            if required not in names:
                problems.append(f"runtime.zip 里缺少 {required}")
        if any(n.startswith("Lib/site-packages/cv2/") and n.endswith(".pyd") for n in names):
            log("cv2: OK")
        else:
            problems.append("runtime.zip 里没有 cv2")

    jars = sorted((ROOT / "mod" / "build" / "libs").glob("shoushi-*-standalone.jar"))
    if jars:
        jar = max(jars, key=lambda p: p.stat().st_mtime)
        log(f"standalone jar: {jar.name}  {jar.stat().st_size / 1024 / 1024:.1f} MB")
    else:
        log("standalone jar 还没生成（cd mod && gradle standaloneJar）")

    for problem in problems:
        log(f"错误: {problem}")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="组装单 jar 用的内置 Python 运行时")
    parser.add_argument("--keep-temp", action="store_true", help="保留 build/rt 方便排查")
    parser.add_argument("--check", action="store_true", help="只检查已有产物，不重新构建")
    args = parser.parse_args()

    if args.check:
        return check()

    build()
    if not args.keep_temp:
        shutil.rmtree(WHEELS, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
