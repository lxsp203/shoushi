package com.shoushi.gesture.client;

import com.shoushi.gesture.Config;

/**
 * 预览窗口的开关。
 *
 * <p>窗口本身运行在 Python 进程里，真正的状态只有它知道；心跳里带一个 {@code pv} 字段
 * 把"现在是显示还是隐藏"同步过来。这里只负责发一条
 * {@code {"cmd":"preview","on":...}} 过去，所以按 J 永远是把**当前实际状态**取反，
 * 不会出现"我点 X 关掉了，然后按 J 反而又发了个关"这种事。
 */
public final class PreviewToggle {

    /** 连接建立后是否已经把配置里的初始状态同步过去。 */
    private static volatile boolean synced;

    private PreviewToggle() {
    }

    /** 每 tick 调：刚连上（或重连）时，把配置里的初始状态同步一次。 */
    public static void tick() {
        GestureClient client = GestureClient.get();
        if (!client.connected()) {
            synced = false;
            return;
        }
        if (synced) {
            return;
        }
        if (send(client, Config.preview())) {
            synced = true;
        }
    }

    /** 按 J：取反当前状态。返回目标状态（给聊天栏提示用）。 */
    public static boolean toggle() {
        GestureClient client = GestureClient.get();
        boolean next = !client.previewVisible();
        if (send(client, next)) {
            synced = true;
        }
        return next;
    }

    private static boolean send(GestureClient client, boolean on) {
        return client.send("{\"cmd\":\"preview\",\"on\":" + (on ? "true" : "false") + "}");
    }
}
