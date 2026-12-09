package dev.shoushi.jujutsu;

import com.mojang.logging.LogUtils;

import net.minecraftforge.fml.common.Mod;

import org.slf4j.Logger;

/**
 * Shoushi x Jujutsu —— 用手势释放《咒术映界》的技能。
 *
 * <p>这个 mod 自己不识别手势、也不做任何渲染：手势来自 shoushi，
 * 技能来自 jujutsuvfx 的现成道具。它只做一件事 —— 在中间把两者接起来。
 *
 * <p>所以 jujutsuvfx 一行都不用改，它在服务端看到的和玩家手按右键完全一样。
 */
@Mod(ShoushiJujutsu.MODID)
public final class ShoushiJujutsu {

    public static final String MODID = "shoushi_jujutsu";
    public static final Logger LOG = LogUtils.getLogger();

    /** 当前接的技能对应的 jujutsuvfx 物品 ID。 */
    public static final String JUJUTSU_MODID = "jujutsuvfx";

    public ShoushiJujutsu() {
        LOG.info("[shoushi-jujutsu] loaded");
    }
}
