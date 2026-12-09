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

    /** 默认 G 键：开/关手势控制。 */
    public static final KeyMapping TOGGLE = new KeyMapping(
            "key.shoushi.toggle",
            KeyConflictContext.IN_GAME,
            InputConstants.Type.KEYSYM,
            GLFW.GLFW_KEY_G,
            "key.categories.shoushi");

    private ClientSetup() {
    }

    @SubscribeEvent
    public static void onRegisterKeyMappings(RegisterKeyMappingsEvent event) {
        event.register(TOGGLE);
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
            GestureClient.get().start(Config.port());
            GestureService.boot(Minecraft.getInstance().gameDirectory.toPath());
            ShoushiMod.LOG.info("[shoushi] gesture client started, port {}", Config.port());
        });
    }
}
