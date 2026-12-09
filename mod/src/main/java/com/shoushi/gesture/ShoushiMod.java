package com.shoushi.gesture;

import com.mojang.logging.LogUtils;

import net.minecraftforge.fml.ModLoadingContext;
import net.minecraftforge.fml.common.Mod;
import net.minecraftforge.fml.config.ModConfig;

import org.slf4j.Logger;

/**
 * Shoushi Gesture Control —— 用 MediaPipe 识别手势，然后在 Minecraft 里做动作。
 *
 * <p>这是一个纯客户端 mod：Python 端负责摄像头 + 手势识别，通过本地 TCP 把
 * 手势名发给这里；这里只负责"手势 -> 游戏操作"。
 */
@Mod(ShoushiMod.MODID)
public final class ShoushiMod {

    public static final String MODID = "shoushi";
    public static final Logger LOG = LogUtils.getLogger();

    public ShoushiMod() {
        ModLoadingContext.get().registerConfig(ModConfig.Type.CLIENT, Config.SPEC);
        LOG.info("[shoushi] loaded");
    }
}
