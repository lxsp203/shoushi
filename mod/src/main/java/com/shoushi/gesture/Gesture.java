package com.shoushi.gesture;

import java.util.Locale;

/**
 * 手势枚举。名字必须和 Python 端 {@code gestures.py} 里的一致（走网络用的就是这个字符串）。
 */
public enum Gesture {
    NONE,
    FIST,
    OPEN_PALM,
    VICTORY,
    THREE,
    ROCK,
    POINT,
    THUMB_UP,
    PINCH,
    /** 无量空处：食指与中指并拢/交叉，其余蜷起。 */
    VOID,
    /** 虚式·茈：食指+中指压进掌心，拇指压在上面；无名指和小指相对伸直。 */
    PURPLE;

    /** 用于语言文件的键，例如 {@code gesture.shoushi.fist}。 */
    public String translationKey() {
        return "gesture.shoushi." + name().toLowerCase(Locale.ROOT);
    }

    /** 把网络上传来的字符串转成枚举，认不出来就当成 NONE。 */
    public static Gesture fromWire(String raw) {
        if (raw == null) {
            return NONE;
        }
        String key = raw.trim().toUpperCase(Locale.ROOT);
        for (Gesture gesture : values()) {
            if (gesture.name().equals(key)) {
                return gesture;
            }
        }
        return NONE;
    }
}
