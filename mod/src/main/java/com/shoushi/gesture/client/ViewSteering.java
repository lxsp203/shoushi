package com.shoushi.gesture.client;

import com.shoushi.gesture.Config;
import com.shoushi.gesture.Gesture;

import net.minecraft.client.Minecraft;
import net.minecraft.client.player.LocalPlayer;

/**
 * 手控视角：把手在画面里的位置变成相机旋转。
 *
 * <p>为什么需要它 —— 咒术映界的「苍」是**跟着视角走**的：服务端每 tick 算
 * {@code eye + 视线轴 × reach}，视线轴还限制在 2.2°/tick 的转向速度内。
 * 也就是说"苍的扫动"完全由你的视角决定。手势只能按住右键，动不了视角；
 * 想让它跟着手扫，就得有人替你把"手"翻译成"视角"。
 *
 * <p>关键设计：**中位是"开始转向那一刻手在哪"，不是画面正中。**
 * 人举手时手通常在画面下半部分，如果拿画面正中当零点，就等于一直在往下压，
 * 视角会自己慢慢往下沉 —— v1.1.0 早期版本就是这个毛病。
 * 所以每次从"不转向"进入"转向"（按下 H、或者刚起一个手势）时都会重新记中位。
 *
 * <p>映射：
 * <ul>
 *   <li>手相对中位往右偏，视角往右转（和鼠标同一个方向感）；</li>
 *   <li>相对中位往下偏，视角往下看（可用 {@code invertY} 反过来）；</li>
 *   <li>中位周围有一圈死区，手在那儿视角不动，方便"停住"；</li>
 *   <li>偏移量做指数平滑，摄像头抖动不会直接变成画面抖动。</li>
 * </ul>
 */
public final class ViewSteering {

    /** 手部数据超过这么久没更新就当手没了。 */
    private static final long HAND_TIMEOUT_MS = 250L;

    /** 曲线里线性成分的占比：0 = 纯平方（边缘才快），1 = 纯线性。 */
    private static final float LINEAR_BLEND = 0.4F;

    private static volatile boolean enabled;
    private static volatile boolean loaded;

    /** 这一 tick 是不是在转向（用来判断"刚开始"从而重新记中位）。 */
    private static boolean steering;

    /** 中位：开始转向那一刻手的位置。 */
    private static float neutralX = 0.5F;
    private static float neutralY = 0.5F;

    /** 平滑后的偏移，-1 ~ 1。 */
    private static float smoothX;
    private static float smoothY;

    private ViewSteering() {
    }

    /** 客户端初始化时把配置文件里的初值同步过来。 */
    public static void loadRuntimeState() {
        try {
            enabled = Config.viewSteer();
        } catch (Exception ignored) {
            enabled = false;
        }
        loaded = true;
    }

    public static boolean enabled() {
        if (!loaded) {
            loadRuntimeState();
        }
        return enabled;
    }

    public static void toggle() {
        enabled = !enabled();
    }

    public static void tick(Minecraft mc) {
        LocalPlayer player = mc.player;
        if (player == null || mc.level == null || mc.screen != null
                || !enabled() || !Config.runtimeEnabled()) {
            stop();
            return;
        }

        GestureClient client = GestureClient.get();
        if (!client.connected() || !client.handFresh(HAND_TIMEOUT_MS)) {
            stop();
            return;
        }
        if (Config.viewSteerRequireGesture() && GestureController.activeGesture() == Gesture.NONE) {
            stop();
            return;
        }

        if (!steering) {
            // 刚开始转向：把"此刻手在哪"记成中位。
            // 不做这一步的话，手举在画面下方就会被理解成"一直往下压"。
            neutralX = client.handX();
            neutralY = client.handY();
            smoothX = 0.0F;
            smoothY = 0.0F;
            steering = true;
        }

        float range = (float) Config.viewSteerRange();
        float dead = (float) Config.viewSteerDeadZone();
        float dx = shape((client.handX() - neutralX) / range, dead);
        float dy = shape((client.handY() - neutralY) / range, dead);
        if (Config.viewSteerInvertX()) {
            dx = -dx;
        }
        if (Config.viewSteerInvertY()) {
            dy = -dy;
        }

        float alpha = (float) Config.viewSteerSmooth();
        smoothX += (dx - smoothX) * alpha;
        smoothY += (dy - smoothY) * alpha;

        float yaw = smoothX * (float) Config.viewSteerYawSpeed();
        float pitch = smoothY * (float) Config.viewSteerPitchSpeed();

        // 按住手势时把转速压到"跟着视角走的技能"能跟上的程度。
        // jujutsu vfx 的「苍」每 tick 最多转 2.2°（写死的常数，没有配置项），
        // 视角转得比它快，球就会落在后面、离开准星。所以这里按 3D 角速度限速，
        // 而不是分别卡两个轴 —— 斜着甩同样会超。
        if (Config.viewSteerCapWhileHolding()
                && GestureController.activeGesture() != Gesture.NONE) {
            float limit = (float) Config.viewSteerHoldTurnSpeed();
            float total = (float) Math.hypot(yaw, pitch);
            if (total > limit && total > 1.0E-6F) {
                float scale = limit / total;
                yaw *= scale;
                pitch *= scale;
            }
        }

        if (Math.abs(yaw) < 1.0E-3F && Math.abs(pitch) < 1.0E-3F) {
            return;
        }

        player.setYRot(player.getYRot() + yaw);
        float nextPitch = player.getXRot() + pitch;
        player.setXRot(nextPitch > 90.0F ? 90.0F : (nextPitch < -90.0F ? -90.0F : nextPitch));
    }

    /**
     * 相对中位的位移 -> 带死区和曲线的 -1~1 偏转。
     *
     * @param value 位移 / range，正好推到 range 就是满偏
     */
    private static float shape(float value, float dead) {
        if (value > 1.0F) {
            value = 1.0F;
        } else if (value < -1.0F) {
            value = -1.0F;
        }

        float magnitude = Math.abs(value);
        if (magnitude <= dead) {
            return 0.0F;
        }

        float scaled = (magnitude - dead) / Math.max(1.0E-3F, 1.0F - dead);
        if (scaled > 1.0F) {
            scaled = 1.0F;
        }
        // 线性 + 平方混合：中间行程比纯平方跟手，边缘仍然是满速
        float shaped = scaled * (LINEAR_BLEND + (1.0F - LINEAR_BLEND) * scaled);
        return Math.copySign(shaped, value);
    }

    private static void stop() {
        steering = false;
        smoothX = 0.0F;
        smoothY = 0.0F;
    }
}
