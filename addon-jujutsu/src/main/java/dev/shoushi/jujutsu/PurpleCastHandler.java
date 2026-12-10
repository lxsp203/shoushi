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
import net.minecraftforge.event.TickEvent;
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
 * <p><b>识别即释放，不跟手势松手：</b>START 切到 {@code jujutsuvfx:purple} 并按下右键，
 * 按 juju 的 {@code CHARGE_TICKS=32} 蓄满后自动松开，触发 {@code releasePurple}，
 * 再等 {@code VISIBLE_TICKS=122} 的茈动画播完才切回原快捷栏。
 * STOP 不打断——手稍微动一下/提前放下，已经开始的茈照样播完。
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

    /** juju 的茈蓄力：UnlimitedPurpleTiming.CHARGE_TICKS = 32；多给 1 tick 保证蓄满。 */
    private static final int CHARGE_TICKS = 33;
    /** juju 的茈可见动画：UnlimitedPurpleTiming.VISIBLE_TICKS = 122（约 6.1 秒）。 */
    private static final int ANIMATION_TICKS = 122;

    private static boolean casting;
    private static int castingSlot = -1;
    private static int previousSlot = -1;
    private static int releaseIn = -1;
    private static int restoreIn = -1;

    private PurpleCastHandler() {
    }

    @SubscribeEvent
    public static void onGesture(GestureEvent event) {
        if (event.getGesture() != TRIGGER) {
            return;
        }

        Minecraft mc = Minecraft.getInstance();

        if (event.getStage() == GestureEvent.Phase.STOP) {
            // 不松开、不切回：让已经开始的茈把动画播完；真正的释放由 tick 定时器做。
            event.setHandled();
            ShoushiJujutsu.LOG.info("[shoushi-jujutsu] 茈 STOP（不打断，动画继续）");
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
        releaseIn = CHARGE_TICKS;
        restoreIn = -1;
        ShoushiJujutsu.LOG.info("[shoushi-jujutsu] 茈 START（slot={}，蓄力 {}t 后自动释放）",
                slot, CHARGE_TICKS);
    }

    /**
     * 茈的定时器：蓄满自动松开，动画播完再切回快捷栏。
     *
     * <p>STOP 不会取消这里 —— 手提前放下也照样释放、播完。
     */
    @SubscribeEvent
    public static void onClientTick(TickEvent.ClientTickEvent event) {
        if (event.phase != TickEvent.Phase.END) {
            return;
        }
        Minecraft mc = Minecraft.getInstance();
        if (releaseIn > 0) {
            releaseIn--;
            if (releaseIn == 0) {
                mc.options.keyUse.setDown(false);
                casting = false;
                restoreIn = ANIMATION_TICKS;
                ShoushiJujutsu.LOG.info(
                        "[shoushi-jujutsu] 茈 蓄力完成，释放；动画 {}t 后切回", ANIMATION_TICKS);
            }
        }
        if (restoreIn > 0) {
            restoreIn--;
            if (restoreIn == 0) {
                restoreSlot(mc);
                ShoushiJujutsu.LOG.info("[shoushi-jujutsu] 茈 动画结束，切回原快捷栏");
            }
        }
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
