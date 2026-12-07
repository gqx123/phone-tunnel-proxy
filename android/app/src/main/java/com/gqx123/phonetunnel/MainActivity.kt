package com.gqx123.phonetunnel

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import java.net.InetSocketAddress
import java.net.Socket

class MainActivity : Activity() {
    private lateinit var ipInput: EditText
    private lateinit var status: TextView
    private lateinit var logView: TextView
    private val handler = Handler(Looper.getMainLooper())
    private val tick = object : Runnable {
        override fun run() {
            status.text = TunnelService.stateText()
            logView.text = TunnelService.logSnapshot()
            handler.postDelayed(this, 1000)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        }
        val pad = (16 * resources.displayMetrics.density).toInt()
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }
        val title = TextView(this).apply { text = "手机隧道客户端 v1.2"; textSize = 20f }
        ipInput = EditText(this).apply {
            hint = "电脑局域网 IP"
            setText(getSharedPreferences("cfg", MODE_PRIVATE).getString("pc_ip", "10.53.150.16"))
            setSingleLine(true)
        }
        status = TextView(this).apply { text = TunnelService.stateText() }
        val start = Button(this).apply {
            text = "启动并保持前台"
            setOnClickListener { startTunnel() }
        }
        val check = Button(this).apply {
            text = "自检（诊断转发问题）"
            setOnClickListener { selfCheck() }
        }
        val stop = Button(this).apply {
            text = "停止"
            setOnClickListener { stopService(Intent(this@MainActivity, TunnelService::class.java)) }
        }
        logView = TextView(this).apply { textSize = 12f }
        val scroll = ScrollView(this).apply { addView(logView) }
        box.addView(title)
        box.addView(ipInput)
        box.addView(start)
        box.addView(check)
        box.addView(stop)
        box.addView(status)
        box.addView(scroll, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(box)
    }

    private fun startTunnel() {
        val ip = ipInput.text.toString().trim()
        if (ip.isEmpty()) {
            Toast.makeText(this, "请填写电脑 IP", Toast.LENGTH_SHORT).show()
            return
        }
        getSharedPreferences("cfg", MODE_PRIVATE).edit().putString("pc_ip", ip).apply()
        val pm = getSystemService(POWER_SERVICE) as PowerManager
        if (!pm.isIgnoringBatteryOptimizations(packageName)) {
            try {
                startActivity(
                    Intent(
                        Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                        Uri.parse("package:$packageName")
                    )
                )
            } catch (_: Exception) {
            }
        }
        stopService(Intent(this, TunnelService::class.java))
        val i = Intent(this, TunnelService::class.java).putExtra("pc_host", ip)
        if (Build.VERSION.SDK_INT >= 26) startForegroundService(i) else startService(i)
        TunnelService.appendLog("已请求启动服务（目标 $ip）")
    }

    private fun selfCheck() {
        val ip = ipInput.text.toString().trim()
        if (ip.isEmpty()) {
            Toast.makeText(this, "请先填写电脑 IP", Toast.LENGTH_SHORT).show()
            return
        }
        TunnelService.appendLog("── 自检开始 ──")
        Thread {
            try {
                Socket().use { s -> s.connect(InetSocketAddress(ip, 8123), 4000) }
                TunnelService.appendLog("自检1 通过：电脑 8123 端口可达")
            } catch (e: Exception) {
                TunnelService.appendLog("自检1 失败：电脑 8123 不可达（${e.message ?: e.javaClass.simpleName}）。电脑端服务没开，或 IP 填错")
            }
            try {
                Socket().use { s -> s.connect(InetSocketAddress("www.google.com", 443), 5000) }
                TunnelService.appendLog("自检2 通过：本 APP 出站可翻（已走 VPN）")
            } catch (e: Exception) {
                TunnelService.appendLog("自检2 失败：本 APP 出站被墙——请把「手机隧道」勾进 VPN 应用的分应用代理名单，再回来重新自检")
            }
            TunnelService.appendLog("── 自检结束：两项都通过才能正常转发 ──")
        }.start()
    }

    override fun onResume() {
        super.onResume()
        handler.post(tick)
    }

    override fun onPause() {
        super.onPause()
        handler.removeCallbacks(tick)
    }
}
