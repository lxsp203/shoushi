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
 * 手势「无量空处」-> 领域展开「无量空处」。
 *
 * <p>和苍不一样，领域是**按下就成立**的：jujutsuvfx 的 {@code SkillItem} 只在
 * {@code use()} 里调 {@code ClientEvents.start(true, 40.0F, ...)}，{@code releaseUsing}
 * 对 VOID 什么都不做。所以这里的动作是"切到道具 -> 点一下右键 -> 松手"，
 * 而不是像苍那样按住。
 *
 * <p>为什么不干脆按住到手势结束：原版 {@code isUsingItem()} 期间不能攻击/用别的道具，
 * 而领域早就开出来了，多按一秒没有任何意义。所以按下去之后隔几 tick 就松。
 */
@Mod.EventBusSubscriber(modid = ShoushiJujutsu.MODID, value = Dist.CLIENT,
        bus = Mod.EventBusSubscriber.Bus.FORGE)
public final class VoidCastHandler {

    /** 领域道具的注册名（和苍一样按字符串找，不编译依赖 juju）。 */
    private static final ResourceLocation VOID = new ResourceLocation(ShoushiJujutsu.JUJUTSU_MODID, "unlimited_void");

    private static final int HOTBAR_SIZE = 9;

    /** 按下之后等几 tick 再松手 —— 同一 tick 内按下又松开，原版根本发不出这个包。 */
    private static final int RELEASE_AFTER_TICKS = 3;

    private static final Gesture TRIGGER = Gesture.VOID;

    private static boolean casting;
    private static int releaseIn = -1;
    private static int castSlot = -1;
    private static int previousSlot = -1;

    private VoidCastHandler() {
    }

    @SubscribeEvent
    public static void onGesture(GestureEvent event) {
        if (event.getGesture() != TRIGGER) {
            return;
        }

        Minecraft mc = Minecraft.getInstance();

        if (event.getStage() == GestureEvent.Phase.STOP) {
            release(mc);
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
        if (mc.player.isUsingItem() && !isHolding(mc.player, VOID)) {
            return;
        }

        int slot = findInHotbar(mc.player, VOID);
        if (slot < 0) {
            mc.player.displayClientMessage(
                    Component.translatable("msg.shoushi_jujutsu.no_void"), true);
            return;
        }

        event.setHandled();

        if (mc.player.getInventory().selected != slot) {
            previousSlot = mc.player.getInventory().selected;
            castSlot = slot;
            selectSlot(mc, slot);
        }

        mc.options.keyUse.setDown(true);
        casting = true;
        releaseIn = RELEASE_AFTER_TICKS;
    }

    /** 到点松手。领域已经在按下那一刻开出来了，松手对 juju 是空操作。 */
    @SubscribeEvent
    public static void onClientTick(TickEvent.ClientTickEvent event) {
        if (event.phase != TickEvent.Phase.END) {
            return;
        }
        if (releaseIn < 0) {
            return;
        }
        releaseIn--;
        if (releaseIn == 0) {
            releaseIn = -1;
            release(Minecraft.getInstance());
        }
    }

    private static void release(Minecraft mc) {
        if (casting) {
            mc.options.keyUse.setDown(false);
            casting = false;
        }
        releaseIn = -1;
    }

    private static boolean isHolding(Player player, ResourceLocation item) {
        ItemStack stack = player.getMainHandItem();
        return !stack.isEmpty() && item.equals(BuiltInRegistries.ITEM.getKey(stack.getItem()));
    }

    private static int findInHotbar(Player player, ResourceLocation item) {
        for (int i = 0; i < HOTBAR_SIZE; i++) {
            ItemStack stack = player.getInventory().getItem(i);
            if (stack.isEmpty()) {
                continue;
            }
            if (item.equals(BuiltInRegistries.ITEM.getKey(stack.getItem()))) {
                return i;
            }
        }
        return -1;
    }

    private static void restoreSlot(Minecraft mc) {
        if (castSlot < 0 || mc.player == null) {
            castSlot = -1;
            previousSlot = -1;
            return;
        }
        if (mc.player.getInventory().selected == castSlot && previousSlot >= 0
                && previousSlot < HOTBAR_SIZE) {
            selectSlot(mc, previousSlot);
        }
        castSlot = -1;
        previousSlot = -1;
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
