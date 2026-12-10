package com.shoushi.gesture.runtime;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Comparator;
import java.util.function.Supplier;
import java.util.stream.Stream;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * 内置 Python 运行时的解压 + 启动。
 *
 * <p>这个类故意不引用任何 Minecraft / Forge 的类：它只跟文件系统和进程打交道，
 * 所以可以脱离游戏单独跑起来做测试（见 tools 里的自测）。
 *
 * <p>运行时是一份 python-3.11-embed + 依赖 + 我们的脚本，打包成 {@code shoushi-runtime.zip}
 * 塞在 mod jar 里。第一次启动时解压到 {@code .minecraft/shoushi/runtime/}。
 */
public final class PythonRuntime {

    /** 运行时内容变了就把它 +1，mod 会自动重新解压。 */
    public static final String RUNTIME_VERSION = "4";

    private static final String MARKER = "runtime.version";
    private static final int BUFFER = 1 << 16;

    private PythonRuntime() {
    }

    /**
     * 保证 {@code dir} 里是一份完整的运行时。
     *
     * @param dir         解压目标目录
     * @param zipSupplier 提供 {@code shoushi-runtime.zip} 的流；只有在需要解压时才会被调用
     */
    public static Path ensureExtracted(Path dir, Supplier<InputStream> zipSupplier) throws IOException {
        Path marker = dir.resolve(MARKER);
        if (Files.isRegularFile(marker)) {
            String current = Files.readString(marker, StandardCharsets.UTF_8).trim();
            if (RUNTIME_VERSION.equals(current)) {
                return dir;
            }
        }

        deleteRecursively(dir);
        Files.createDirectories(dir);

        try (InputStream raw = zipSupplier.get()) {
            if (raw == null) {
                throw new IOException("mod 里找不到内置运行时 shoushi-runtime.zip");
            }
            try (ZipInputStream zip = new ZipInputStream(new BufferedInputStream(raw, BUFFER))) {
                byte[] buffer = new byte[BUFFER];
                ZipEntry entry;
                while ((entry = zip.getNextEntry()) != null) {
                    // zip slip 防护：条目解析出来必须还在目标目录里
                    Path target = dir.resolve(entry.getName()).normalize();
                    if (!target.startsWith(dir)) {
                        continue;
                    }
                    if (entry.isDirectory()) {
                        Files.createDirectories(target);
                        continue;
                    }
                    Path parent = target.getParent();
                    if (parent != null) {
                        Files.createDirectories(parent);
                    }
                    try (OutputStream out = new BufferedOutputStream(Files.newOutputStream(target), BUFFER)) {
                        int read;
                        while ((read = zip.read(buffer)) > 0) {
                            out.write(buffer, 0, read);
                        }
                    }
                }
            }
        }

        Files.writeString(marker, RUNTIME_VERSION, StandardCharsets.UTF_8);
        return dir;
    }

    /** 用来判断一份运行时是不是已经就绪（不触发解压）。 */
    public static boolean isReady(Path dir) {
        return Files.isRegularFile(dir.resolve(MARKER))
                && Files.isRegularFile(dir.resolve("python.exe"))
                && Files.isRegularFile(dir.resolve("app").resolve("gesture_server.py"));
    }

    /**
     * 启动手势服务进程。
     *
     * <p>传了 {@code --parent-pid}：Python 那边会开一个线程 wait 在我们的进程句柄上，
     * 游戏一没就自己退出，不会留下孤儿进程。注意**不能**用"读 stdin 等 EOF"来实现 ——
     * 在 Windows 上那样会一直占着 GIL 把解释器冻住（实测 import cv2 直接卡死）。
     * 另外 JVM 这边还注册了 shutdown hook 兜底。
     *
     * <p>{@code --view-steer} 是无条件下发的：开着它 Python 才会每帧带一个掌心坐标，
     * 不然游戏里按 H 打开手控视角也收不到数据。代价只是 30 Hz 的几十字节小包。
     */
    public static Process start(Path runtimeDir, int port, Path logFile, boolean preview,
                                int window, int votes) throws IOException {
        Path exe = runtimeDir.resolve("python.exe");
        Path appDir = runtimeDir.resolve("app");
        Path script = appDir.resolve("gesture_server.py");
        if (!Files.isRegularFile(exe)) {
            throw new IOException("找不到内置 Python: " + exe);
        }
        if (!Files.isRegularFile(script)) {
            throw new IOException("找不到手势脚本: " + script);
        }

        Path parent = logFile.getParent();
        if (parent != null) {
            Files.createDirectories(parent);
        }
        Files.deleteIfExists(logFile);

        ProcessBuilder builder = new ProcessBuilder(
                exe.toString(),
                "-u",
                "-X", "utf8",
                script.toString(),
                preview ? "--preview" : "--no-preview",
                "--parent-pid", Long.toString(ProcessHandle.current().pid()),
                "--port", Integer.toString(port),
                "--window", Integer.toString(window),
                "--votes", Integer.toString(votes),
                "--view-steer");
        builder.directory(appDir.toFile());
        builder.redirectErrorStream(true);
        builder.redirectOutput(ProcessBuilder.Redirect.to(logFile.toFile()));
        // 关掉 mediapipe 那些 clearcut 遥测噪音
        builder.environment().put("GLOG_minloglevel", "2");

        Process process = builder.start();
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            process.destroy();
            try {
                if (!process.waitFor(2, java.util.concurrent.TimeUnit.SECONDS)) {
                    process.destroyForcibly();
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                process.destroyForcibly();
            }
        }, "shoushi-runtime-shutdown"));
        return process;
    }

    private static void deleteRecursively(Path dir) throws IOException {
        if (!Files.exists(dir)) {
            return;
        }
        try (Stream<Path> walk = Files.walk(dir)) {
            walk.sorted(Comparator.reverseOrder()).forEach(path -> {
                try {
                    Files.deleteIfExists(path);
                } catch (IOException ignored) {
                    // 有文件正被占用就算了，反正下一步会覆盖
                }
            });
        }
    }
}
