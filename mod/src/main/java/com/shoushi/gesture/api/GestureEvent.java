package com.shoushi.gesture.api;

import com.shoushi.gesture.Gesture;

import net.minecraftforge.eventbus.api.Event;

/**
 * 手势事件。由 shoushi 在"确认换手势"的那一刻发到 {@code MinecraftForge.EVENT_BUS}。
 *
 * <p>这是给附属 mod 用的唯一接口 —— 附属不需要知道 MediaPipe、摄像头、TCP 的任何细节，
 * 只需要订阅这个事件。
 *
 * <p>用法：
 * <pre>{@code
 * @SubscribeEvent
 * public static void onGesture(GestureEvent event) {
 *     if (event.getGesture() != Gesture.OPEN_PALM) return;
 *     if (event.getStage() == GestureEvent.Phase.START) {
 *         event.setHandled();   // 可选：只是个标记，见 setHandled() 的说明
 *         ...
 *     } else {
 *         ...
 *     }
 * }
 * }</pre>
 *
 * <p><b>START 和 STOP 是成对的</b>：同一个手势开始时会发 START，结束（换成别的手势、
 * 打开 GUI、关掉开关、Python 断流）时一定会补一个 STOP。所以"按住不放"类技能可以
 * 直接用 START 按下、STOP 松开，不用担心松不掉。
 */
public class GestureEvent extends Event {

    public enum Phase {
        /** 手势刚刚被确认。 */
        START,
        /** 之前那个手势结束了。 */
        STOP
    }

    private final Gesture gesture;
    private final Phase phase;
    private boolean handled;

    public GestureEvent(Gesture gesture, Phase phase) {
        this.gesture = gesture;
        this.phase = phase;
    }

    public Gesture getGesture() {
        return gesture;
    }

    /**
     * 这是开始还是结束。
     *
     * <p>注意不能叫 {@code getPhase()} —— Forge 的 {@link Event} 基类已经有同名方法了。
     */
    public Phase getStage() {
        return phase;
    }

    /**
     * 声明这个手势已经被处理了。
     *
     * <p><b>当前它只是一个标记，不参与调度。</b>shoushi 自己不做任何原版动作，也不会因为
     * 谁调用了它就把事件从后面的监听器那里收回去 —— Forge 的事件总线会把同一个事件发给
     * 所有订阅者。所以多个附属如果绑了同一个手势，它们会<b>同时</b>响应；真的要互斥，
     * 得各自检查 {@link #isHandled()} 并用 {@code EventPriority} 约定先后。
     *
     * <p>保留这个方法是为了以后做优先级协商，以及给日志/调试用。对 STOP 事件调用也安全。
     */
    public void setHandled() {
        this.handled = true;
    }

    public boolean isHandled() {
        return handled;
    }
}
