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
 *   <li>这里再要求同一个手势稳定保持 {@code stableMs} 毫秒，才发 START；</li>
 *   <li>打开任何 GUI、关掉开关、或者断流时，立刻补一个 STOP。</li>
 * </ol>
 *
 * <p>START / STOP 一定成对，所以附属 mod 可以用它来做"按住"类技能。
 */
public final class GestureController {

    private static Gesture candidate = Gesture.NONE;
    private static long candidateSince;
    private static Gesture activeGesture = Gesture.NONE;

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
        if (raw != Gesture.NONE && client.confidence() + 1.0E-4F >= (float) Config.minConfidence()) {
            target = raw;
        }

        long now = System.currentTimeMillis();
        if (target != candidate) {
            candidate = target;
            candidateSince = now;
        }

        if (now - candidateSince >= Config.stableMs() && candidate != activeGesture) {
            fireChange(candidate);
        }
    }

    /** 手势真的换了：先 STOP 旧的，再 START 新的。 */
    private static void fireChange(Gesture next) {
        Gesture previous = activeGesture;
        activeGesture = next;

        if (previous != Gesture.NONE) {
            MinecraftForge.EVENT_BUS.post(new GestureEvent(previous, GestureEvent.Phase.STOP));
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
        }
        activeGesture = Gesture.NONE;
        candidate = Gesture.NONE;
        candidateSince = 0L;
    }

    /** 当前正在生效的手势，给 HUD 用。 */
    public static Gesture activeGesture() {
        return activeGesture;
    }
}
