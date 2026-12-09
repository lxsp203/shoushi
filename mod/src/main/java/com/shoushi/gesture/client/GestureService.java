package com.shoushi.gesture.client;

import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.function.Supplier;

import com.shoushi.gesture.Config;
import com.shoushi.gesture.ShoushiMod;
import com.shoushi.gesture.runtime.PythonRuntime;

import net.minecraftforge.fml.ModList;
import net.minecraftforge.forgespi.language.IModFileInfo;

/**
 * 内置运行时的启动流程（单 jar 模式）。
 *
 * <p>顺序很重要：
 * <ol>
 *   <li>先让 {@link GestureClient} 去连端口 —— 如果你自己开了 {@code run_server.bat}，这里就够了；</li>
 *   <li>等一小会还连不上，才解压内置运行时（192 MB，不能卡在主线程上，所以丢到后台线程）；</li>
 *   <li>解压完再起进程，mod 的连接线程会自己接上去。</li>
 * </ol>
 * 这样手动跑 Python 的人不会被白解压 192 MB。
 */
public final class GestureService {

    private static final long MANUAL_GRACE_MS = 1500L;

    private static volatile boolean booted;

    private GestureService() {
    }

    public static void boot(Path gameDirectory) {
        if (booted) {
            return;
        }
        booted = true;
        if (!Config.embeddedRuntime()) {
            ShoushiMod.LOG.info("[shoushi] 内置运行时已关闭，只连接外部 Python");
            return;
        }

        Thread worker = new Thread(() -> run(gameDirectory), "shoushi-runtime-boot");
        worker.setDaemon(true);
        worker.start();
    }

    private static void run(Path gameDirectory) {
        int port = Config.port();
        Path home = gameDirectory.resolve("shoushi");
        Path runtimeDir = home.resolve("runtime");

        // 1) 先给"用户自己开着的 Python"一点机会
        long deadline = System.currentTimeMillis() + MANUAL_GRACE_MS;
        while (System.currentTimeMillis() < deadline) {
            if (GestureClient.get().connected()) {
                ShoushiMod.LOG.info("[shoushi] 检测到已经在运行的 Python 手势服务，跳过一次内置运行时");
                return;
            }
            sleep(100L);
        }

        // 2) 解压（第一次要几秒到十几秒）
        try {
            if (!PythonRuntime.isReady(runtimeDir)) {
                if (!hasEmbeddedRuntime()) {
                    ShoushiMod.LOG.info("[shoushi] 这个 jar 里没有内置运行时（精简版），只连接外部 Python");
                    return;
                }
                ShoushiMod.LOG.info("[shoushi] 第一次运行，正在解压内置 Python 运行时到 {}", runtimeDir);
                long started = System.currentTimeMillis();
                PythonRuntime.ensureExtracted(runtimeDir, resourceSupplier());
                ShoushiMod.LOG.info("[shoushi] 运行时解压完成，用了 {} ms", System.currentTimeMillis() - started);
            }
        } catch (Exception e) {
            ShoushiMod.LOG.error("[shoushi] 解压内置运行时失败，请改用 python\\run_server.bat 手动启动", e);
            return;
        }

        // 3) 起进程
        try {
            Path log = home.resolve("gesture-server.log");
            Process process = PythonRuntime.start(runtimeDir, port, log, Config.preview(),
                    Config.window(), Config.votes());
            ShoushiMod.LOG.info("[shoushi] 内置手势服务已启动 (pid={})，日志: {}", process.pid(), log);
        } catch (Exception e) {
            ShoushiMod.LOG.error("[shoushi] 启动内置手势服务失败", e);
        }
    }

    /** 这个 jar 里到底有没有带运行时（精简版 jar 是没有的）。 */
    private static boolean hasEmbeddedRuntime() {
        try {
            IModFileInfo info = ModList.get().getModFileById(ShoushiMod.MODID);
            if (info != null) {
                Path path = info.getFile().findResource("shoushi-runtime.zip");
                if (path != null && Files.isRegularFile(path)) {
                    return true;
                }
            }
        } catch (Exception ignored) {
            // findResource 找不到时会抛，落到下面用 classloader 再试一次
        }
        return GestureService.class.getResource("/shoushi-runtime.zip") != null;
    }

    private static Supplier<InputStream> resourceSupplier() {
        return () -> {
            try {
                IModFileInfo info = ModList.get().getModFileById(ShoushiMod.MODID);
                if (info != null) {
                    Path path = info.getFile().findResource("shoushi-runtime.zip");
                    if (Files.isRegularFile(path)) {
                        return Files.newInputStream(path);
                    }
                }
            } catch (Exception e) {
                ShoushiMod.LOG.warn("[shoushi] 从 mod 文件里取运行时失败，改用 classloader", e);
            }
            return GestureService.class.getResourceAsStream("/shoushi-runtime.zip");
        };
    }

    private static void sleep(long millis) {
        try {
            Thread.sleep(millis);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
