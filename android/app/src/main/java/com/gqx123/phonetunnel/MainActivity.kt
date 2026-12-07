package com.gqx123.phonetunnel

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast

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
        val title = TextView(this).apply { text = "手机隧道客户端"; textSize = 20f }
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
        val stop = Button(this).apply {
            text = "停止"
            setOnClickListener { stopService(Intent(this@MainActivity, TunnelService::class.java)) }
        }
        logView = TextView(this).apply { textSize = 12f }
        val scroll = ScrollView(this).apply { addView(logView) }
        box.addView(title)
        box.addView(ipInput)
        box.addView(start)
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
        stopService(Intent(this, TunnelService::class.java))
        val i = Intent(this, TunnelService::class.java).putExtra("pc_host", ip)
        if (Build.VERSION.SDK_INT >= 26) startForegroundService(i) else startService(i)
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
