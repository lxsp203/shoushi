package com.shoushi.gesture.client;

import com.shoushi.gesture.Config;
import com.shoushi.gesture.Gesture;
import com.shoushi.gesture.api.GestureEvent;

import net.minecraft.client.Minecraft;
import net.minecraftforge.common.MinecraftForge;

/**
 * 手势状态机：从 TCP 收到的手势，去抖之后变成 {@link GestureEvent}。
 *
 * <p>这个 mod 不再自带任何"原版动作"。它只做三件事：
 * <ol>
 *   <li>Python 端已经做过滑动窗口投票；</li>
 *   <li>这里在**进入**时卡两道门槛 —— 投票比例 {@code minConfidence} 和"姿势离阈值多远"
 *       {@code minMargin} —— 然后要求同一个手势稳定保持 {@code stableMs} 毫秒；
 *       进入后不再重卡，避免按住期间裕度抖一下就把技能松开；</li>
 *   <li>手势结束、打开任何 GUI、关掉开关、或者断流时，立刻补一个 STOP，
 *       并且在 {@code cooldownMs} 内不再接同一个手势。</li>
 * </ol>
 *
 * <p>START / STOP 一定成对，所以附属 mod 可以用它来做"按住"类技能。
 */
public final class GestureController {

    private static final float EPSILON = 1.0E-4F;

    private static Gesture candidate = Gesture.NONE;
    private static long candidateSince;
    private static Gesture activeGesture = Gesture.NONE;

    /** 刚结束的那个手势，在 cooldownUntil 之前不再接。 */
    private static Gesture cooldownGesture = Gesture.NONE;
    private static long cooldownUntil;

    private GestureController() {
    }

    public static void tick(Minecraft mc) {
        if (mc.player == null || mc.level == null) {
            reset();
            return;
        }

        GestureClient client = GestureClient.get();

        // 开着背包、Python 挂掉、或者手动关掉开关：立刻结束当前手势
        if (mc.screen != null || !Config.runtimeEnabled() || !client.isFresh(Config.staleMs())) {
            reset();
            return;
        }

        Gesture target = Gesture.NONE;
        Gesture raw = client.gesture();
        if (raw != Gesture.NONE) {
            // 已经在按住的手势不再看 margin/confidence —— 这两道门只负责“进入”。
            // Python 的标签会在姿势消失/换手势时自己变掉，所以不会松不掉；
            // 反过来，如果每个 tick 都拿确认那一刻的裕度重新卡，姿势后来变稳了
            // 也永远进不来（这就是“摆对有时不触发”的根因之一）。
            boolean holding = raw == activeGesture;
            if (holding
                    || (client.confidence() + EPSILON >= (float) Config.minConfidence()
                        && client.margin() + EPSILON >= (float) Config.minMargin())) {
                target = raw;
            }
        }

        long now = System.currentTimeMillis();

        // 冷却：刚结束的那个手势，短时间内不再接一次 —— 手抖一下不会连发
        if (target != Gesture.NONE && target == cooldownGesture && now < cooldownUntil) {
            target = Gesture.NONE;
        }

        if (target != candidate) {
            candidate = target;
            candidateSince = now;
        }

        if (now - candidateSince >= Config.stableMs() && candidate != activeGesture) {
            fireChange(candidate, now);
        }
    }

    /** 手势真的换了：先 STOP 旧的，再 START 新的。 */
    private static void fireChange(Gesture next, long now) {
        Gesture previous = activeGesture;
        activeGesture = next;

        if (previous != Gesture.NONE) {
            MinecraftForge.EVENT_BUS.post(new GestureEvent(previous, GestureEvent.Phase.STOP));
            startCooldown(previous, now);
        }
        if (next != Gesture.NONE) {
            MinecraftForge.EVENT_BUS.post(new GestureEvent(next, GestureEvent.Phase.START));
        }
    }

    /** 结束当前手势并清空状态。重复调用几乎无开销。 */
    public static void reset() {
        if (activeGesture == Gesture.NONE && candidate == Gesture.NONE) {
            return;
        }
        if (activeGesture != Gesture.NONE) {
            MinecraftForge.EVENT_BUS.post(new GestureEvent(activeGesture, GestureEvent.Phase.STOP));
            startCooldown(activeGesture, System.currentTimeMillis());
        }
        activeGesture = Gesture.NONE;
        candidate = Gesture.NONE;
        candidateSince = 0L;
    }

    private static void startCooldown(Gesture gesture, long now) {
        cooldownGesture = gesture;
        cooldownUntil = now + Config.cooldownMs();
    }

    /** 当前正在生效的手势，给 HUD 用。 */
    public static Gesture activeGesture() {
        return activeGesture;
    }

    /** 这个手势现在是不是还在冷却里（给附属 mod 和 HUD 参考用）。 */
    public static boolean isCoolingDown(Gesture gesture) {
        return gesture != Gesture.NONE && gesture == cooldownGesture
                && System.currentTimeMillis() < cooldownUntil;
    }

    /** 距离冷却结束还有多少毫秒（0 表示没在冷却）。 */
    public static long cooldownRemaining() {
        return Math.max(0L, cooldownUntil - System.currentTimeMillis());
    }
}
