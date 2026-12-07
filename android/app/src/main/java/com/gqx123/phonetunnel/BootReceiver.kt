package com.gqx123.phonetunnel

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        val ip = context.getSharedPreferences("cfg", Context.MODE_PRIVATE).getString("pc_ip", "") ?: return
        if (ip.isEmpty()) return
        val i = Intent(context, TunnelService::class.java).putExtra("pc_host", ip)
        if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(i) else context.startService(i)
    }
}
