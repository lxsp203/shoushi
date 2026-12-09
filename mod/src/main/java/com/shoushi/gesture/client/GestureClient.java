package com.shoushi.gesture.client;

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.shoushi.gesture.Gesture;

/**
 * 后台线程，连 Python 端的 TCP 服务，读一行一个 JSON 的手势消息。
 *
 * <p>这里绝不碰 Minecraft 的任何对象：它只更新几个 volatile 字段，
 * 真正的动作由 {@link GestureController} 在主线程的 tick 里执行。
 * 所以不需要 {@code Minecraft#execute} 来回切线程。
 */
public final class GestureClient {

    private static final GestureClient INSTANCE = new GestureClient();
    private static final int RECONNECT_DELAY_MS = 2000;
    private static final int CONNECT_TIMEOUT_MS = 1500;

    private final Object lock = new Object();

    private Thread thread;
    private volatile boolean running;
    private volatile Socket socket;
    private volatile Writer out;
    private volatile int port = 8765;

    private volatile Gesture gesture = Gesture.NONE;
    private volatile float confidence = 0.0F;
    private volatile float margin = 0.0F;
    private volatile boolean handVisible;
    private volatile boolean connected;
    private volatile long lastPacketAt;
    private volatile String lastError = "";

    /** 掌心在归一化画面里的坐标（0~0.5~1），手控视角用。 */
    private volatile float handX = 0.5F;
    private volatile float handY = 0.5F;
    private volatile long handAt;

    /** Python 端预览窗口现在是显示还是隐藏（由心跳里的 pv 字段同步）。 */
    private volatile boolean previewVisible = true;

    /** 必须写死 IPv4 回环。
     *
     * <p>不能用 {@code InetAddress.getLoopbackAddress()}：JVM 带
     * {@code -Djava.net.preferIPv6Addresses=system} 时（ForgeGradle 的 runClient 就带，
     * 不少启动器也会加）它会返回 {@code ::1}，而 Python 那边只监听 127.0.0.1，
     * 结果就是永远连不上、一直重试。
     */
    private static final String LOOPBACK_HOST = "127.0.0.1";

    private GestureClient() {
    }

    public static GestureClient get() {
        return INSTANCE;
    }

    /** 启动（或者换端口重启）后台连接线程。重复调用是安全的。 */
    public void start(int newPort) {
        synchronized (lock) {
            boolean portChanged = newPort != port;
            port = newPort;
            if (running && !portChanged) {
                return;
            }
            if (running) {
                stopLocked();
            }
            running = true;
            thread = new Thread(this::runLoop, "shoushi-gesture-client");
            thread.setDaemon(true);
            thread.start();
        }
    }

    public void stop() {
        synchronized (lock) {
            stopLocked();
        }
    }

    private void stopLocked() {
        running = false;
        closeQuietly(socket);
        socket = null;
        Thread current = thread;
        thread = null;
        if (current != null) {
            current.interrupt();
        }
        connected = false;
    }

    // ------------------------------------------------------------------ 线程体
    private void runLoop() {
        while (running) {
            Socket candidate = null;
            try {
                candidate = new Socket();
                socket = candidate;
                candidate.connect(new InetSocketAddress(LOOPBACK_HOST, port), CONNECT_TIMEOUT_MS);
                candidate.setTcpNoDelay(true);
                candidate.setKeepAlive(true);

                connected = true;
                lastError = "";

                Writer outgoing = new BufferedWriter(
                        new OutputStreamWriter(candidate.getOutputStream(), StandardCharsets.UTF_8));
                out = outgoing;

                try (BufferedReader reader = new BufferedReader(
                        new InputStreamReader(candidate.getInputStream(), StandardCharsets.UTF_8))) {
                    String line;
                    while (running && (line = reader.readLine()) != null) {
                        handleLine(line);
                    }
                }
            } catch (IOException e) {
                lastError = e.getClass().getSimpleName()
                        + (e.getMessage() == null ? "" : (": " + e.getMessage()));
            } finally {
                out = null;
                connected = false;
                closeQuietly(candidate);
                if (socket == candidate) {
                    socket = null;
                }
            }

            if (!running) {
                break;
            }
            try {
                Thread.sleep(RECONNECT_DELAY_MS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                break;
            }
        }
    }

    private void handleLine(String line) {
        if (line.isEmpty()) {
            return;
        }
        try {
            JsonObject obj = JsonParser.parseString(line).getAsJsonObject();
            if (obj.has("g")) {
                gesture = Gesture.fromWire(obj.get("g").getAsString());
            }
            if (obj.has("c")) {
                confidence = obj.get("c").getAsFloat();
            }
            if (obj.has("m")) {
                margin = obj.get("m").getAsFloat();
            }
            if (obj.has("h")) {
                handVisible = obj.get("h").getAsInt() != 0;
            }
            if (obj.has("pv")) {
                previewVisible = obj.get("pv").getAsInt() != 0;
            }
            if (obj.has("p") && obj.get("p").isJsonArray()) {
                JsonArray point = obj.getAsJsonArray("p");
                if (point.size() >= 2) {
                    handX = point.get(0).getAsFloat();
                    handY = point.get(1).getAsFloat();
                    handAt = System.currentTimeMillis();
                }
            }
        } catch (RuntimeException e) {
            lastError = "bad packet: " + e.getMessage();
        } finally {
            // 包到了就算活着 —— 即使这一条解析失败，也别让 staleMs 误判成断流
            lastPacketAt = System.currentTimeMillis();
        }
    }

    private static void closeQuietly(Socket socket) {
        if (socket == null) {
            return;
        }
        try {
            socket.close();
        } catch (IOException ignored) {
        }
    }

    /**
     * 往 Python 端发一行命令（目前用来开关预览窗口）。没连上就返回 false。
     *
     * <p>协议是"服务端只发、客户端只收"，这里是唯一的反向通道，保持同一份 JSON 行格式。
     */
    public boolean send(String json) {
        Writer writer = out;
        if (writer == null || !connected) {
            return false;
        }
        try {
            writer.write(json);
            writer.write('\n');
            writer.flush();
            return true;
        } catch (IOException e) {
            lastError = "send failed: " + e.getMessage();
            return false;
        }
    }

    // ------------------------------------------------------------------ 只读视图
    public Gesture gesture() {
        return gesture;
    }

    public float confidence() {
        return confidence;
    }

    /** 这个手势离判定阈值有多远（0 = 压在阈值上，1 = 很稳）。 */
    public float margin() {
        return margin;
    }

    public boolean handVisible() {
        return handVisible;
    }

    public boolean connected() {
        return connected;
    }

    public String lastError() {
        return lastError;
    }

    public long lastPacketAt() {
        return lastPacketAt;
    }

    /** 数据是否还"新鲜"：超过 maxAgeMs 没收到东西就认为 Python 端没在跑。 */
    public boolean isFresh(long maxAgeMs) {
        long last = lastPacketAt;
        return last != 0L && System.currentTimeMillis() - last <= maxAgeMs;
    }

    /** 掌心坐标是不是刚更新过（手控视角用，比 isFresh 严得多）。 */
    public boolean handFresh(long maxAgeMs) {
        long last = handAt;
        return last != 0L && System.currentTimeMillis() - last <= maxAgeMs;
    }

    /** 掌心在归一化画面里的 x（0 左 1 右）。 */
    public float handX() {
        return handX;
    }

    /** 掌心在归一化画面里的 y（0 上 1 下）。 */
    public float handY() {
        return handY;
    }

    /** Python 端预览窗口当前是不是显示着。 */
    public boolean previewVisible() {
        return previewVisible;
    }
}
