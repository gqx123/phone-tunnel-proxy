package com.gqx123.phonetunnel

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import java.io.InputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.text.SimpleDateFormat
import java.util.Collections
import java.util.Date
import java.util.Locale
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger

class TunnelService : Service() {
    companion object {
        const val PC_PORT = 8123
        const val TOKEN = "Xq7Lm2Vt9Rk4Zp8Wc3Hn6Yb"
        const val POOL = 16
        private val READY = AtomicInteger(0)
        private val ACTIVE = AtomicInteger(0)
        private val logs = ArrayDeque<String>()

        @Volatile
        private var svcRunning = false

        fun stateText(): String =
            if (svcRunning) "运行中：就绪 ${READY.get()}/$POOL，转发中 ${ACTIVE.get()}" else "未运行"

        fun logSnapshot(): String = synchronized(logs) { logs.joinToString("\n") }

        fun appendLog(m: String) {
            val t = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())
            synchronized(logs) {
                logs.addLast("$t  $m")
                while (logs.size > 200) logs.removeFirst()
            }
        }
    }

    @Volatile
    private var running = false

    @Volatile
    private var pcHost = ""
    private var exec: ExecutorService? = null
    private var wake: PowerManager.WakeLock? = null
    private val tracked = Collections.synchronizedSet(HashSet<Socket>())

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val host = intent?.getStringExtra("pc_host")
        if (!host.isNullOrEmpty()) pcHost = host
        if (pcHost.isEmpty()) {
            stopSelf()
            return START_NOT_STICKY
        }
        startAsForeground()
        if (!running) {
            running = true
            svcRunning = true
            exec = Executors.newCachedThreadPool()
            val pm = getSystemService(POWER_SERVICE) as PowerManager
            wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "PhoneTunnel:core").apply { acquire() }
            appendLog("启动：目标 $pcHost:$PC_PORT，池 $POOL")
            repeat(POOL) { i ->
                val ex = exec
                if (ex != null) ex.submit { worker(i) }
            }
        }
        return START_STICKY
    }

    private fun startAsForeground() {
        val chId = "tunnel"
        val nm = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel(chId, "隧道", NotificationManager.IMPORTANCE_LOW))
        val n = Notification.Builder(this, chId)
            .setContentTitle("手机隧道运行中")
            .setContentText("$pcHost:$PC_PORT 池 $POOL")
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setOngoing(true)
            .build()
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else {
            startForeground(1, n)
        }
    }

    private fun worker(i: Int) {
        var delay = 1000L
        while (running) {
            val s = Socket()
            try {
                s.connect(InetSocketAddress(pcHost, PC_PORT), 10000)
                s.tcpNoDelay = true
                s.keepAlive = true
                tracked.add(s)
                val inp = s.getInputStream()
                val out = s.getOutputStream()
                s.soTimeout = 10000
                out.write(("TOKEN $TOKEN\n").toByteArray(Charsets.US_ASCII))
                out.flush()
                val line = readLineRaw(inp)
                if (line?.trim() != "OK") {
                    appendLog("[$i] 认证失败（${line ?: "无响应"}），5 秒后重试")
                    closeQuietly(s)
                    tracked.remove(s)
                    sleepBreakable(5000)
                    continue
                }
                s.soTimeout = 0
                delay = 1000L
                READY.incrementAndGet()
                appendLog("[$i] 已就绪")
                val first = ByteArray(65536)
                val n = try {
                    inp.read(first)
                } catch (e: Exception) {
                    -1
                }
                READY.decrementAndGet()
                if (n <= 0) {
                    appendLog("[$i] 连接被电脑关闭")
                    closeQuietly(s)
                    tracked.remove(s)
                    continue
                }
                tracked.remove(s)
                appendLog("[$i] 被使用，转发中")
                ACTIVE.incrementAndGet()
                val payload = first.copyOf(n)
                val ex = exec
                if (ex == null || ex.isShutdown) {
                    ACTIVE.decrementAndGet()
                    closeQuietly(s)
                    break
                }
                ex.submit {
                    try {
                        relay(payload, s)
                    } finally {
                        ACTIVE.decrementAndGet()
                        closeQuietly(s)
                    }
                }
            } catch (e: Exception) {
                closeQuietly(s)
                tracked.remove(s)
                if (!running) break
                appendLog("[$i] 连接失败: ${e.message ?: e.javaClass.simpleName}，${delay / 1000} 秒后重试")
                sleepBreakable(delay)
                delay = minOf(delay * 2, 30000L)
            }
        }
    }

    private fun relay(first: ByteArray, tunnel: Socket) {
        val head = String(first, Charsets.ISO_8859_1)
        val firstLine = head.substringBefore("\r\n").substringBefore("\n")
        val parts = firstLine.split(" ")
        var target: Socket? = null
        try {
            if (parts.size >= 2 && parts[0].equals("CONNECT", ignoreCase = true)) {
                val authority = parts[1]
                var host: String
                var port = 443
                if (authority.startsWith("[")) {
                    val end = authority.indexOf(']')
                    host = authority.substring(1, end)
                    if (authority.length > end + 2) port = authority.substring(end + 2).toIntOrNull() ?: 443
                } else {
                    val idx = authority.lastIndexOf(':')
                    if (idx > 0 && authority.count { it == ':' } == 1) {
                        host = authority.substring(0, idx)
                        port = authority.substring(idx + 1).toIntOrNull() ?: 443
                    } else {
                        host = authority
                    }
                }
                val t = Socket()
                t.connect(InetSocketAddress(host, port), 15000)
                t.tcpNoDelay = true
                tunnel.getOutputStream().apply {
                    write("HTTP/1.1 200 Connection established\r\n\r\n".toByteArray(Charsets.US_ASCII))
                    flush()
                }
                target = t
                appendLog("CONNECT $host:$port 已建立")
            } else if (parts.size >= 2 && parts[1].startsWith("http://", ignoreCase = true)) {
                val u = Uri.parse(parts[1])
                val host = u.host ?: throw IllegalArgumentException("bad url")
                val port = if (u.port > 0) u.port else 80
                val t = Socket()
                t.connect(InetSocketAddress(host, port), 15000)
                t.tcpNoDelay = true
                t.getOutputStream().write(first)
                t.getOutputStream().flush()
                target = t
                appendLog("HTTP $host:$port 已建立")
            } else {
                appendLog("未知请求: $firstLine")
                return
            }
            val tgt = target ?: return
            val t1 = Thread { pipe(tunnel.getInputStream(), tgt.getOutputStream()) }
            val t2 = Thread { pipe(tgt.getInputStream(), tunnel.getOutputStream()) }
            t1.isDaemon = true
            t2.isDaemon = true
            t1.start()
            t2.start()
            t1.join()
            t2.join()
            appendLog("转发结束")
        } catch (e: Exception) {
            appendLog("转发异常: ${e.message ?: e.javaClass.simpleName}（出站失败多因 VPN 名单未勾本 APP）")
        } finally {
            closeQuietly(target)
            closeQuietly(tunnel)
        }
    }

    private fun pipe(inp: InputStream, out: OutputStream) {
        val buf = ByteArray(65536)
        try {
            while (true) {
                val n = inp.read(buf)
                if (n < 0) break
                out.write(buf, 0, n)
                out.flush()
            }
        } catch (_: Exception) {
        } finally {
            try {
                out.close()
            } catch (_: Exception) {
            }
        }
    }

    private fun readLineRaw(inp: InputStream): String? {
        val sb = StringBuilder()
        while (sb.length < 8192) {
            val b = inp.read()
            if (b == -1) return if (sb.isEmpty()) null else sb.toString()
            if (b == 10) return sb.toString().trimEnd('\r')
            sb.append(b.toChar())
        }
        return sb.toString()
    }

    private fun sleepBreakable(ms: Long) {
        try {
            Thread.sleep(ms)
        } catch (_: InterruptedException) {
        }
    }

    private fun closeQuietly(s: Socket?) {
        try {
            s?.close()
        } catch (_: Exception) {
        }
    }

    override fun onDestroy() {
        running = false
        exec?.shutdownNow()
        val list = synchronized(tracked) { tracked.toList() }
        for (s in list) closeQuietly(s)
        synchronized(tracked) { tracked.clear() }
        try {
            wake?.release()
        } catch (_: Exception) {
        }
        svcRunning = false
        appendLog("服务已停止")
        super.onDestroy()
    }
}
