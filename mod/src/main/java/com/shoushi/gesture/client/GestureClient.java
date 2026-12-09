package com.shoushi.gesture.client;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;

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
    private volatile int port = 8765;

    private volatile Gesture gesture = Gesture.NONE;
    private volatile float confidence = 0.0F;
    private volatile boolean handVisible;
    private volatile boolean connected;
    private volatile long lastPacketAt;
    private volatile String lastError = "";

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
            if (obj.has("h")) {
                handVisible = obj.get("h").getAsInt() != 0;
            }
            lastPacketAt = System.currentTimeMillis();
        } catch (RuntimeException e) {
            lastError = "bad packet: " + e.getMessage();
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

    // ------------------------------------------------------------------ 只读视图
    public Gesture gesture() {
        return gesture;
    }

    public float confidence() {
        return confidence;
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
}
