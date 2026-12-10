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
    public static final ForgeConfigSpec.IntValue COOLDOWN_MS;
    public static final ForgeConfigSpec.IntValue WINDOW;
    public static final ForgeConfigSpec.IntValue VOTES;
    public static final ForgeConfigSpec.DoubleValue MIN_CONFIDENCE;
    public static final ForgeConfigSpec.DoubleValue MIN_MARGIN;

    public static final ForgeConfigSpec.BooleanValue VIEW_STEER;
    public static final ForgeConfigSpec.BooleanValue VIEW_STEER_REQUIRE_GESTURE;
    public static final ForgeConfigSpec.DoubleValue VIEW_STEER_YAW_SPEED;
    public static final ForgeConfigSpec.DoubleValue VIEW_STEER_PITCH_SPEED;
    public static final ForgeConfigSpec.DoubleValue VIEW_STEER_RANGE;
    public static final ForgeConfigSpec.BooleanValue VIEW_STEER_CAP_WHILE_HOLDING;
    public static final ForgeConfigSpec.DoubleValue VIEW_STEER_HOLD_TURN_SPEED;
    public static final ForgeConfigSpec.DoubleValue VIEW_STEER_DEAD_ZONE;
    public static final ForgeConfigSpec.DoubleValue VIEW_STEER_SMOOTH;
    public static final ForgeConfigSpec.BooleanValue VIEW_STEER_INVERT_X;
    public static final ForgeConfigSpec.BooleanValue VIEW_STEER_INVERT_Y;

    static {
        BUILDER.comment("Shoushi Gesture Control -- client settings").push("general");

        ENABLED = BUILDER
                .comment("Start with gesture detection enabled. You can toggle it in game at any time",
                        "(default key: 【 / [).")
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
                .defineInRange("stableMs", 200, 0, 5000);

        STALE_MS = BUILDER
                .comment("If no packet arrives for this long, treat the hand as gone and release everything.",
                        "Keeps addon state from sticking when the Python helper is closed.")
                .defineInRange("staleMs", 1200, 200, 60000);

        COOLDOWN_MS = BUILDER
                .comment("After a gesture ends, ignore that same gesture for this long, in milliseconds.",
                        "Stops a flickering hand from re-firing the same action over and over.")
                .defineInRange("cooldownMs", 400, 0, 5000);

        WINDOW = BUILDER
                .comment("Voting window size in frames (passed to the Python helper as --window).",
                        "Bigger = steadier but slower.")
                .defineInRange("window", 8, 2, 60);

        VOTES = BUILDER
                .comment("How many frames of the window must agree before a gesture counts",
                        "(passed to the Python helper as --votes).",
                        "votes / window is what gets compared against minConfidence.")
                .defineInRange("votes", 6, 1, 60);

        MIN_CONFIDENCE = BUILDER
                .comment("Ignore gestures whose confidence is below this value (0.0 - 1.0).",
                        "Confidence is the fraction of the voting window that agreed (votes / window).")
                .defineInRange("minConfidence", 0.6D, 0.0D, 1.0D);

        MIN_MARGIN = BUILDER
                .comment("Ignore gestures whose pose is too close to the decision thresholds.",
                        "Each rule reports how far past its thresholds the hand is (0 = right on the",
                        "edge, 1 = comfortably inside). Raising this is the most effective way to",
                        "stop 'almost a palm' poses from firing an action.")
                .defineInRange("minMargin", 0.35D, 0.0D, 1.0D);

        BUILDER.pop();

        BUILDER.comment("Steer the camera by moving your hand (off by default; toggle in game with 】).",
                "The Python helper streams the palm position ~30 times a second; this turns the",
                "offset from the centre of the camera image into camera rotation, so a hold-gesture",
                "that follows your view (like a charged projectile) sweeps when you move your hand.")
                .push("viewSteer");

        VIEW_STEER = BUILDER
                .comment("Enable hand steering on start. Toggle at any time with 】.")
                .define("enabled", false);

        VIEW_STEER_REQUIRE_GESTURE = BUILDER
                .comment("Only steer while a gesture is actually held.",
                        "Turn this off if you want the camera to follow your hand all the time.")
                .define("requireGesture", true);

        VIEW_STEER_YAW_SPEED = BUILDER
                .comment("Degrees per tick when the hand is at the edge of the image (left/right).",
                        "20 ticks per second, so 9.0 ~= 180 deg/s.")
                .defineInRange("yawSpeed", 9.0D, 0.0D, 40.0D);

        VIEW_STEER_PITCH_SPEED = BUILDER
                .comment("Degrees per tick when the hand is at the edge of the image (up/down).")
                .defineInRange("pitchSpeed", 6.0D, 0.0D, 40.0D);

        VIEW_STEER_RANGE = BUILDER
                .comment("How far the hand must travel from its NEUTRAL position to reach full speed.",
                        "Neutral is wherever the hand was when steering started (H pressed, or a",
                        "gesture just began) - not the centre of the camera image. That is why the",
                        "view does not drift when you hold your hand low.",
                        "Measured in fractions of the image: 0.22 ~= a fifth of the way across.",
                        "Smaller = twitchier; bigger = you have to move further.")
                .defineInRange("range", 0.22D, 0.05D, 0.50D);

        VIEW_STEER_CAP_WHILE_HOLDING = BUILDER
                .comment("Slow the camera down while a gesture is held, so effects that follow",
                        "your view can keep up.",
                        "Jujutsu VFX's 'Blue' turns its aim at most 2.2 degrees per tick",
                        "(44 deg/s) - a hardcoded constant with no config option. Turning faster",
                        "than that just leaves the sphere behind, off the crosshair.",
                        "So during a hold the combined rotation is capped by holdTurnSpeed.")
                .define("capWhileHolding", true);

        VIEW_STEER_HOLD_TURN_SPEED = BUILDER
                .comment("Degrees per tick cap (combined yaw+pitch) while a gesture is held.",
                        "2.0 keeps the sphere glued to the crosshair with a little margin;",
                        "2.2 is exactly its limit; above that it starts lagging behind.")
                .defineInRange("holdTurnSpeed", 2.0D, 0.2D, 12.0D);

        VIEW_STEER_DEAD_ZONE = BUILDER
                .comment("Fraction of that range where the hand does nothing (0.0 - 0.9).",
                        "Keeps a slightly off-neutral hand from drifting the camera.")
                .defineInRange("deadZone", 0.15D, 0.0D, 0.9D);

        VIEW_STEER_SMOOTH = BUILDER
                .comment("Smoothing applied to the hand offset each tick (0.05 = very smooth/slow,",
                        "1.0 = raw). Camera / tracking jitter shows up as shake at high values.")
                .defineInRange("smooth", 0.35D, 0.05D, 1.0D);

        VIEW_STEER_INVERT_X = BUILDER
                .comment("Flip left/right steering.")
                .define("invertX", false);

        VIEW_STEER_INVERT_Y = BUILDER
                .comment("Flip up/down steering (hand down looks down by default).")
                .define("invertY", false);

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
            return 200;
        }
    }

    public static int staleMs() {
        try {
            return STALE_MS.get();
        } catch (Exception e) {
            return 1200;
        }
    }

    public static int cooldownMs() {
        try {
            return COOLDOWN_MS.get();
        } catch (Exception e) {
            return 400;
        }
    }

    public static int window() {
        try {
            return WINDOW.get();
        } catch (Exception e) {
            return 8;
        }
    }

    public static int votes() {
        try {
            return VOTES.get();
        } catch (Exception e) {
            return 6;
        }
    }

    public static double minConfidence() {
        try {
            return MIN_CONFIDENCE.get();
        } catch (Exception e) {
            return 0.6D;
        }
    }

    public static double minMargin() {
        try {
            return MIN_MARGIN.get();
        } catch (Exception e) {
            return 0.35D;
        }
    }

    // ---------------------------------------------------------------- 手控视角
    public static boolean viewSteer() {
        try {
            return VIEW_STEER.get();
        } catch (Exception e) {
            return false;
        }
    }

    public static boolean viewSteerRequireGesture() {
        try {
            return VIEW_STEER_REQUIRE_GESTURE.get();
        } catch (Exception e) {
            return true;
        }
    }

    public static double viewSteerYawSpeed() {
        try {
            return VIEW_STEER_YAW_SPEED.get();
        } catch (Exception e) {
            return 6.0D;
        }
    }

    public static double viewSteerPitchSpeed() {
        try {
            return VIEW_STEER_PITCH_SPEED.get();
        } catch (Exception e) {
            return 4.0D;
        }
    }

    public static double viewSteerDeadZone() {
        try {
            return VIEW_STEER_DEAD_ZONE.get();
        } catch (Exception e) {
            return 0.15D;
        }
    }

    public static double viewSteerRange() {
        try {
            return VIEW_STEER_RANGE.get();
        } catch (Exception e) {
            return 0.22D;
        }
    }

    public static boolean viewSteerCapWhileHolding() {
        try {
            return VIEW_STEER_CAP_WHILE_HOLDING.get();
        } catch (Exception e) {
            return true;
        }
    }

    public static double viewSteerHoldTurnSpeed() {
        try {
            return VIEW_STEER_HOLD_TURN_SPEED.get();
        } catch (Exception e) {
            return 2.0D;
        }
    }

    public static double viewSteerSmooth() {
        try {
            return VIEW_STEER_SMOOTH.get();
        } catch (Exception e) {
            return 0.35D;
        }
    }

    public static boolean viewSteerInvertX() {
        try {
            return VIEW_STEER_INVERT_X.get();
        } catch (Exception e) {
            return false;
        }
    }

    public static boolean viewSteerInvertY() {
        try {
            return VIEW_STEER_INVERT_Y.get();
        } catch (Exception e) {
            return false;
        }
    }

    /** 给调试/日志用的一行摘要。 */
    public static List<String> describe() {
        return List.of("port=" + port(), "stableMs=" + stableMs(), "staleMs=" + staleMs(),
                "cooldownMs=" + cooldownMs(), "window=" + window(), "votes=" + votes(),
                "minConfidence=" + minConfidence(), "minMargin=" + minMargin());
    }
}
