package com.shoushi.gesture.client;

import com.shoushi.gesture.Config;
import com.shoushi.gesture.ShoushiMod;

import net.minecraft.client.Minecraft;
import net.minecraft.network.chat.Component;
import net.minecraftforge.api.distmarker.Dist;
import net.minecraftforge.event.TickEvent;
import net.minecraftforge.eventbus.api.SubscribeEvent;
import net.minecraftforge.fml.common.Mod;

/**
 * 每 tick 抓一次状态：处理开关热键，然后驱动手势状态机和手控视角。
 * 只在 FORGE 事件总线、只在客户端生效。
 */
@Mod.EventBusSubscriber(modid = ShoushiMod.MODID, value = Dist.CLIENT, bus = Mod.EventBusSubscriber.Bus.FORGE)
public final class ClientGameEvents {

    private ClientGameEvents() {
    }

    @SubscribeEvent
    public static void onClientTick(TickEvent.ClientTickEvent event) {
        if (event.phase != TickEvent.Phase.END) {
            return;
        }

        Minecraft mc = Minecraft.getInstance();

        while (ClientSetup.TOGGLE.consumeClick()) {
            Config.toggle();
            if (mc.player != null) {
                mc.player.displayClientMessage(Component.translatable(
                        Config.runtimeEnabled() ? "msg.shoushi.enabled" : "msg.shoushi.disabled"), true);
            }
        }

        while (ClientSetup.VIEW_STEER.consumeClick()) {
            ViewSteering.toggle();
            if (mc.player != null) {
                mc.player.displayClientMessage(Component.translatable(
                        ViewSteering.enabled() ? "msg.shoushi.view_on" : "msg.shoushi.view_off"), true);
            }
        }

        while (ClientSetup.PREVIEW.consumeClick()) {
            boolean on = PreviewToggle.toggle();
            if (mc.player != null) {
                mc.player.displayClientMessage(Component.translatable(
                        on ? "msg.shoushi.preview_on" : "msg.shoushi.preview_off"), true);
            }
        }

        PreviewToggle.tick();
        GestureController.tick(mc);
        ViewSteering.tick(mc);
    }
}
