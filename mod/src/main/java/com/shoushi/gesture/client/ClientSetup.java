package com.shoushi.gesture.client;

import com.mojang.blaze3d.platform.InputConstants;
import com.shoushi.gesture.Config;
import com.shoushi.gesture.ShoushiMod;

import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraftforge.api.distmarker.Dist;
import net.minecraftforge.client.event.RegisterGuiOverlaysEvent;
import net.minecraftforge.client.event.RegisterKeyMappingsEvent;
import net.minecraftforge.client.settings.KeyConflictContext;
import net.minecraftforge.eventbus.api.SubscribeEvent;
import net.minecraftforge.fml.common.Mod;
import net.minecraftforge.fml.event.lifecycle.FMLClientSetupEvent;

import org.lwjgl.glfw.GLFW;

/**
 * 客户端初始化：注册键位、HUD，并连上 Python 端。
 * 只在 MOD 事件总线、只在客户端生效。
 */
@Mod.EventBusSubscriber(modid = ShoushiMod.MODID, value = Dist.CLIENT, bus = Mod.EventBusSubscriber.Bus.MOD)
public final class ClientSetup {

    // 默认键：Minecraft 里显示为 [ ] \；中文输入法下这三颗键就是 【 】 、。
    /** 默认 【 键：开/关手势控制。 */
    public static final KeyMapping TOGGLE = new KeyMapping(
            "key.shoushi.toggle",
            KeyConflictContext.IN_GAME,
            InputConstants.Type.KEYSYM,
            GLFW.GLFW_KEY_LEFT_BRACKET,
            "key.categories.shoushi");

    /** 默认 】 键：开/关"手控视角"。 */
    public static final KeyMapping VIEW_STEER = new KeyMapping(
            "key.shoushi.view_steer",
            KeyConflictContext.IN_GAME,
            InputConstants.Type.KEYSYM,
            GLFW.GLFW_KEY_RIGHT_BRACKET,
            "key.categories.shoushi");

    /** 默认 、 键：开/关摄像头预览窗口。 */
    public static final KeyMapping PREVIEW = new KeyMapping(
            "key.shoushi.preview",
            KeyConflictContext.IN_GAME,
            InputConstants.Type.KEYSYM,
            GLFW.GLFW_KEY_BACKSLASH,
            "key.categories.shoushi");

    private ClientSetup() {
    }

    @SubscribeEvent
    public static void onRegisterKeyMappings(RegisterKeyMappingsEvent event) {
        event.register(TOGGLE);
        event.register(VIEW_STEER);
        event.register(PREVIEW);
    }

    @SubscribeEvent
    public static void onRegisterOverlays(RegisterGuiOverlaysEvent event) {
        event.registerAboveAll("gesture_hud",
                (gui, graphics, partialTick, screenWidth, screenHeight)
                        -> GestureHud.render(graphics, screenWidth, screenHeight));
    }

    @SubscribeEvent
    public static void onClientSetup(FMLClientSetupEvent event) {
        event.enqueueWork(() -> {
            Config.loadRuntimeState();
            ViewSteering.loadRuntimeState();
            GestureClient.get().start(Config.port());
            GestureService.boot(Minecraft.getInstance().gameDirectory.toPath());
            ShoushiMod.LOG.info("[shoushi] gesture client started, {}",
                    String.join(" ", Config.describe()));
        });
    }
}
