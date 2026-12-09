package com.shoushi.gesture.client;

import com.shoushi.gesture.Config;
import com.shoushi.gesture.Gesture;

import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.GuiGraphics;
import net.minecraft.network.chat.Component;

/**
 * 左上角的小指示器：当前手势 + Python 端连接状态（+ 手控视角开关）。
 * 嫌挡视线可以在配置里把 showHud 关掉。
 */
public final class GestureHud {

    private static final int BACKGROUND = 0xA0101010;
    private static final int TEXT = 0xFFE6E6E6;
    private static final int OK = 0xFF5CD65C;
    private static final int BAD = 0xFFFF6B6B;
    private static final int ACCENT = 0xFF6FC3FF;

    private static final int LINE_HEIGHT = 11;

    private GestureHud() {
    }

    public static void render(GuiGraphics graphics, int screenWidth, int screenHeight) {
        Minecraft mc = Minecraft.getInstance();
        if (mc.player == null || mc.font == null || mc.screen != null) {
            return;
        }
        if (!Config.showHud()) {
            return;
        }

        GestureClient client = GestureClient.get();
        boolean live = client.connected() && client.isFresh(Config.staleMs());

        Gesture gesture = GestureController.activeGesture();
        if (gesture == Gesture.NONE) {
            gesture = client.gesture();
        }

        String line1 = Component.translatable("hud.shoushi.line",
                Component.translatable(gesture.translationKey()).getString()).getString();
        String line2 = Component.translatable(
                live ? "hud.shoushi.connected" : "hud.shoushi.disconnected").getString();
        String line3 = null;
        if (ViewSteering.enabled()) {
            line3 = Component.translatable("hud.shoushi.view_steer").getString();
        }

        int width = Math.max(mc.font.width(line1), mc.font.width(line2)) + 12;
        if (line3 != null) {
            width = Math.max(width, mc.font.width(line3) + 12);
        }
        int x = 4;
        int y = 4;
        int height = 16 + (line3 == null ? LINE_HEIGHT : LINE_HEIGHT * 2);

        graphics.fill(x, y, x + width, y + height, BACKGROUND);
        graphics.fill(x, y, x + 2, y + height, live ? OK : BAD);
        graphics.drawString(mc.font, line1, x + 7, y + 5, TEXT, true);
        graphics.drawString(mc.font, line2, x + 7, y + 5 + LINE_HEIGHT, live ? OK : BAD, true);
        if (line3 != null) {
            graphics.drawString(mc.font, line3, x + 7, y + 5 + LINE_HEIGHT * 2, ACCENT, true);
        }
    }
}
