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
 * 手势「食指」-> 术式反转·赫。
 *
 * <p>手型来自原作/参考视频：赫是<b>只伸食指</b>、其余三指蜷起、拇指压在拳上
 * （约 196.8s 红色那段）；无量的印是食指+中指（{@link Gesture#VOID}），
 * 苍是张开手掌（{@link Gesture#OPEN_PALM}）。所以这里不需要新增手势，
 * 直接用基座已有的 {@link Gesture#POINT}。
 *
 * <p>和苍一样按住右键：START 时切到 {@code jujutsuvfx:red} 并按下，STOP 时松开。
 * 先按"按住"实现（和苍一致）；如果实测发现 juju 的赫是一次性技能、按住会重复放，
 * 把这里改成 {@link VoidCastHandler} 那种"点一下、隔几 tick 松手"即可。
 * 出手前如果玩家正在吃/喝/拉弓就不抢；STOP 时把快捷栏切回原来那格。
 */
@Mod.EventBusSubscriber(modid = ShoushiJujutsu.MODID, value = Dist.CLIENT,
        bus = Mod.EventBusSubscriber.Bus.FORGE)
public final class RedCastHandler {

    /** 赫的注册名。和苍一样按字符串找，不编译依赖 juju。 */
    private static final ResourceLocation RED = new ResourceLocation(ShoushiJujutsu.JUJUTSU_MODID, "red");

    private static final int HOTBAR_SIZE = 9;

    /** 赫要绑定的手势：只伸食指。 */
    private static final Gesture TRIGGER = Gesture.POINT;

    private static boolean casting;
    /** 我们为这次施法切过去的格子（-1 = 没切过）。 */
    private static int castingSlot = -1;
    /** 施法前玩家所在的格子，STOP 时切回去。 */
    private static int previousSlot = -1;

    private RedCastHandler() {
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
                ShoushiJujutsu.LOG.info("[shoushi-jujutsu] 赫 STOP（松开右键）");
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
        if (mc.player.isUsingItem() && !isHoldingRed(mc.player)) {
            return;
        }

        int slot = findInHotbar(mc.player);
        if (slot < 0) {
            // 没带赫：把手势让回去，玩家还能正常挖方块/放方块
            ShoushiJujutsu.LOG.info("[shoushi-jujutsu] 赫 START：快捷栏里没有 jujutsuvfx:red");
            mc.player.displayClientMessage(
                    Component.translatable("msg.shoushi_jujutsu.no_red"), true);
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
        ShoushiJujutsu.LOG.info("[shoushi-jujutsu] 赫 START（slot={}，按住右键）", slot);
    }

    private static boolean isHoldingRed(Player player) {
        ItemStack stack = player.getMainHandItem();
        return !stack.isEmpty() && RED.equals(BuiltInRegistries.ITEM.getKey(stack.getItem()));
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

    /** 在快捷栏 0-8 格里找赫。 */
    private static int findInHotbar(Player player) {
        for (int i = 0; i < HOTBAR_SIZE; i++) {
            ItemStack stack = player.getInventory().getItem(i);
            if (stack.isEmpty()) {
                continue;
            }
            if (RED.equals(BuiltInRegistries.ITEM.getKey(stack.getItem()))) {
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
