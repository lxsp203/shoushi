package com.shoushi.gesture;

import java.util.List;

import net.minecraftforge.common.ForgeConfigSpec;

/**
 * 客户端配置（{@code config/shoushi-client.toml}）。
 *
 * <p>这个 mod 只负责"认手势"，不决定手势要干什么 —— 那部分交给附属 mod
 * 订阅 {@link com.shoushi.gesture.api.GestureEvent} 来做。
 */
public final class Config {

    private static final ForgeConfigSpec.Builder BUILDER = new ForgeConfigSpec.Builder();

    public static final ForgeConfigSpec.BooleanValue ENABLED;
    public static final ForgeConfigSpec.BooleanValue SHOW_HUD;
    public static final ForgeConfigSpec.BooleanValue EMBEDDED_RUNTIME;
    public static final ForgeConfigSpec.BooleanValue PREVIEW;
    public static final ForgeConfigSpec.IntValue PORT;
    public static final ForgeConfigSpec.IntValue STABLE_MS;
    public static final ForgeConfigSpec.IntValue STALE_MS;
    public static final ForgeConfigSpec.DoubleValue MIN_CONFIDENCE;

    static {
        BUILDER.comment("Shoushi Gesture Control -- client settings").push("general");

        ENABLED = BUILDER
                .comment("Start with gesture detection enabled. You can toggle it in game at any time",
                        "(default key: G).")
                .define("enabled", true);

        SHOW_HUD = BUILDER
                .comment("Show the small gesture/connection indicator in the top-left corner.")
                .define("showHud", true);

        EMBEDDED_RUNTIME = BUILDER
                .comment("Use the Python runtime bundled inside this jar (single-jar install).",
                        "The first launch extracts it to <game>/shoushi/runtime (~190 MB) and takes a few seconds.",
                        "Set this to false if you prefer to start python\\run_server.bat yourself.")
                .define("embeddedRuntime", true);

        PORT = BUILDER
                .comment("TCP port the Python helper listens on. Must match --port of gesture_server.py.")
                .defineInRange("port", 8765, 1024, 65535);

        PREVIEW = BUILDER
                .comment("Show a small always-on-top camera window with the hand skeleton,",
                        "so you can see what the recognizer sees while playing.",
                        "Set to false if you don't want an extra window.")
                .define("preview", true);

        STABLE_MS = BUILDER
                .comment("How long a gesture must stay unchanged before it fires, in milliseconds.",
                        "Raise it if gestures trigger too easily, lower it if it feels laggy.")
                .defineInRange("stableMs", 120, 0, 5000);

        STALE_MS = BUILDER
                .comment("If no packet arrives for this long, treat the hand as gone and release everything.",
                        "Keeps addon state from sticking when the Python helper is closed.")
                .defineInRange("staleMs", 1200, 200, 60000);

        MIN_CONFIDENCE = BUILDER
                .comment("Ignore gestures whose confidence is below this value (0.0 - 1.0).")
                .defineInRange("minConfidence", 0.5D, 0.0D, 1.0D);

        BUILDER.pop();
    }

    public static final ForgeConfigSpec SPEC = BUILDER.build();

    /** 运行时的开关，键位 G 会翻它；初值取自配置文件。 */
    private static volatile boolean runtimeEnabled = true;
    private static volatile boolean runtimeLoaded = false;

    private Config() {
    }

    /** 在客户端初始化时调用一次，把配置文件里的初始值同步到运行时开关。 */
    public static void loadRuntimeState() {
        try {
            runtimeEnabled = ENABLED.get();
        } catch (Exception ignored) {
            runtimeEnabled = true;
        }
        runtimeLoaded = true;
    }

    public static boolean runtimeEnabled() {
        if (!runtimeLoaded) {
            loadRuntimeState();
        }
        return runtimeEnabled;
    }

    public static void toggle() {
        runtimeEnabled = !runtimeEnabled();
    }

    public static boolean showHud() {
        try {
            return SHOW_HUD.get();
        } catch (Exception e) {
            return true;
        }
    }

    public static int port() {
        try {
            return PORT.get();
        } catch (Exception e) {
            return 8765;
        }
    }

    public static boolean embeddedRuntime() {
        try {
            return EMBEDDED_RUNTIME.get();
        } catch (Exception e) {
            return true;
        }
    }

    /** 是否弹出摄像头预览窗口。 */
    public static boolean preview() {
        try {
            return PREVIEW.get();
        } catch (Exception e) {
            return true;
        }
    }

    public static int stableMs() {
        try {
            return STABLE_MS.get();
        } catch (Exception e) {
            return 120;
        }
    }

    public static int staleMs() {
        try {
            return STALE_MS.get();
        } catch (Exception e) {
            return 1200;
        }
    }

    public static double minConfidence() {
        try {
            return MIN_CONFIDENCE.get();
        } catch (Exception e) {
            return 0.5D;
        }
    }

    /** 给调试/日志用的一行摘要。 */
    public static List<String> describe() {
        return List.of("port=" + port(), "stableMs=" + stableMs(), "staleMs=" + staleMs());
    }
}
