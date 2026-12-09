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
 * 手势「张开手掌」-> 术式顺转·苍。
 *
 * <p>做三件事：
 * <ol>
 *   <li>在快捷栏里找 {@code jujutsuvfx:blue}，找到就切过去（找不到就什么都不做，把手势让回给 shoushi）；</li>
 *   <li>START 时按住右键（{@code keyUse.setDown(true)}），
 *       这样原版才会走 {@code Player.startUsingItem} —— 也就是 juju 的蓄力阶段；</li>
 *   <li>STOP 时松开（{@code setDown(false)}），原版才会调 {@code releaseUsingItem}，
 *       苍才会「定点」。<b>不能直接调 gameMode.useItem</b>：原版只在 keyUse 松开时才
 *       触发 release，绕过去的话苍会一直挂着松不了手。</li>
 * </ol>
 *
 * <p>所以游戏里的手感就是：<b>摆出张掌 = 苍往前推，手放下 = 苍停住</b>，
 * 和动画里「按住推出去、松手定点」完全一致。
 *
 * <p>另外两处体贴：
 * <ul>
 *   <li>出手前如果玩家本来就在用别的东西（吃东西、拉弓），不抢；</li>
 *   <li>STOP 时把快捷栏切回原来那格 —— 万一误触了，至少手上的东西不会被换走。</li>
 * </ul>
 */
@Mod.EventBusSubscriber(modid = ShoushiJujutsu.MODID, value = Dist.CLIENT,
        bus = Mod.EventBusSubscriber.Bus.FORGE)
public final class BlueCastHandler {

    /** 苍的注册名。按字符串找，不依赖 juju 的编译期依赖，它换版本也不会坏。 */
    private static final ResourceLocation BLUE = new ResourceLocation(ShoushiJujutsu.JUJUTSU_MODID, "blue");

    private static final int HOTBAR_SIZE = 9;

    /** 苍要绑定的手势。 */
    private static final Gesture TRIGGER = Gesture.OPEN_PALM;

    private static boolean casting;
    /** 我们为这次施法切过去的格子（-1 = 没切过）。 */
    private static int castingSlot = -1;
    /** 施法前玩家所在的格子，STOP 时切回去。 */
    private static int previousSlot = -1;

    private BlueCastHandler() {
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
        // 正在用别的东西（吃/喝/拉弓）：别抢，这一下让给玩家自己
        if (mc.player.isUsingItem() && !isHoldingBlue(mc.player)) {
            return;
        }

        int slot = findInHotbar(mc.player);
        if (slot < 0) {
            // 没带苍：把手势让回去，玩家还能正常挖方块/放方块
            mc.player.displayClientMessage(
                    Component.translatable("msg.shoushi_jujutsu.no_blue"), true);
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
    }

    private static boolean isHoldingBlue(Player player) {
        ItemStack stack = player.getMainHandItem();
        return !stack.isEmpty() && BLUE.equals(BuiltInRegistries.ITEM.getKey(stack.getItem()));
    }

    /** 收起手势时把快捷栏切回施法前那格（前提是玩家没自己换过）。 */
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

    /** 在快捷栏 0-8 格里找苍。 */
    private static int findInHotbar(Player player) {
        for (int i = 0; i < HOTBAR_SIZE; i++) {
            ItemStack stack = player.getInventory().getItem(i);
            if (stack.isEmpty()) {
                continue;
            }
            if (BLUE.equals(BuiltInRegistries.ITEM.getKey(stack.getItem()))) {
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
        // 让服务端也切过来，否则服务端会认为你还拿着原来那格
        if (mc.getConnection() != null) {
            mc.getConnection().send(new ServerboundSetCarriedItemPacket(slot));
        }
    }
}
