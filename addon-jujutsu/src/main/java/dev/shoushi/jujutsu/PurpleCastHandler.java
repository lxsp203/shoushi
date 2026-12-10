package dev.shoushi.jujutsu;

import com.shoushi.gesture.Gesture;
import com.shoushi.gesture.api.GestureEvent;

import net.minecraft.client.Minecraft;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.network.chat.Component;
import net.minecraft.network.protocol.game.ServerboundSetCarriedItemPacket;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.ItemStack;
import net.minecraftforge.api.distmarker.Dist;
import net.minecraftforge.eventbus.api.SubscribeEvent;
import net.minecraftforge.fml.ModList;
import net.minecraftforge.fml.common.Mod;

/**
 * 手势「虚式·茈」-> 虚式「茈」。
 *
 * <p>手型来自参考视频/原作：<b>拇指压住食指+中指（捏合，像弹指），无名指和小指伸直</b>，
 * 紫色光球就在拇指和两指的捏合处。它和无量（食指+中指伸直、无名/小指蜷起）是
 * 完全相反的指型，所以不会混。
 *
 * <p>和苍/赫一样按住右键：START 切到 {@code jujutsuvfx:purple} 并按下，
 * STOP 松开。juju 的 {@code SkillItem.releaseUsing} 对 PURPLE 走
 * {@code releasePurple}，所以“松开收手”的语义和苍/赫一致。
 */
@Mod.EventBusSubscriber(modid = ShoushiJujutsu.MODID, value = Dist.CLIENT,
        bus = Mod.EventBusSubscriber.Bus.FORGE)
public final class PurpleCastHandler {

    /** 虚式·茈的注册名。 */
    private static final ResourceLocation PURPLE =
            new ResourceLocation(ShoushiJujutsu.JUJUTSU_MODID, "purple");

    private static final int HOTBAR_SIZE = 9;

    /** 茈要绑定的手势：拇指压两指、无名/小指伸直。 */
    private static final Gesture TRIGGER = Gesture.PURPLE;

    private static boolean casting;
    private static int castingSlot = -1;
    private static int previousSlot = -1;

    private PurpleCastHandler() {
    }

    @SubscribeEvent
    public static void onGesture(GestureEvent event) {
        if (event.getGesture() != TRIGGER) {
            return;
        }

        Minecraft mc = Minecraft.getInstance();

        if (event.getStage() == GestureEvent.Phase.STOP) {
            if (casting) {
                mc.options.keyUse.setDown(false);
                casting = false;
                event.setHandled();
                ShoushiJujutsu.LOG.info("[shoushi-jujutsu] 茈 STOP（松开右键）");
            }
            restoreSlot(mc);
            return;
        }

        // ---- START ----
        if (mc.player == null) {
            return;
        }
        if (!ModList.get().isLoaded(ShoushiJujutsu.JUJUTSU_MODID)) {
            return;
        }
        // 正在用别的东西（吃/喝/拉弓）：别抢
        if (mc.player.isUsingItem() && !isHoldingPurple(mc.player)) {
            return;
        }

        int slot = findInHotbar(mc.player);
        if (slot < 0) {
            ShoushiJujutsu.LOG.info("[shoushi-jujutsu] 茈 START：快捷栏里没有 jujutsuvfx:purple");
            mc.player.displayClientMessage(
                    Component.translatable("msg.shoushi_jujutsu.no_purple"), true);
            return;
        }

        event.setHandled();

        if (mc.player.getInventory().selected != slot) {
            previousSlot = mc.player.getInventory().selected;
            castingSlot = slot;
            selectSlot(mc, slot);
        }
        mc.options.keyUse.setDown(true);
        casting = true;
        ShoushiJujutsu.LOG.info("[shoushi-jujutsu] 茈 START（slot={}，按住右键）", slot);
    }

    private static boolean isHoldingPurple(Player player) {
        ItemStack stack = player.getMainHandItem();
        return !stack.isEmpty() && PURPLE.equals(BuiltInRegistries.ITEM.getKey(stack.getItem()));
    }

    private static void restoreSlot(Minecraft mc) {
        if (castingSlot < 0 || mc.player == null) {
            castingSlot = -1;
            previousSlot = -1;
            return;
        }
        if (mc.player.getInventory().selected == castingSlot && previousSlot >= 0
                && previousSlot < HOTBAR_SIZE) {
            selectSlot(mc, previousSlot);
        }
        castingSlot = -1;
        previousSlot = -1;
    }

    private static int findInHotbar(Player player) {
        for (int i = 0; i < HOTBAR_SIZE; i++) {
            ItemStack stack = player.getInventory().getItem(i);
            if (stack.isEmpty()) {
                continue;
            }
            if (PURPLE.equals(BuiltInRegistries.ITEM.getKey(stack.getItem()))) {
                return i;
            }
        }
        return -1;
    }

    private static void selectSlot(Minecraft mc, int slot) {
        if (mc.player == null || mc.player.getInventory().selected == slot) {
            return;
        }
        mc.player.getInventory().selected = slot;
        if (mc.getConnection() != null) {
            mc.getConnection().send(new ServerboundSetCarriedItemPacket(slot));
        }
    }
}
