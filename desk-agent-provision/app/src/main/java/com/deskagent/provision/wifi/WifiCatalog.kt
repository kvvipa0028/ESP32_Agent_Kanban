package com.deskagent.provision.wifi

import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.wifi.ScanResult
import android.net.wifi.WifiManager
import android.os.Build
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CancellableContinuation
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.coroutines.resume

class WifiCatalog(context: Context) {
    private val app = context.applicationContext

    @SuppressLint("MissingPermission")
    suspend fun load(): List<String> = withContext(Dispatchers.Main.immediate) {
        if (Build.VERSION.SDK_INT < 33) {
            throw IllegalStateException("这个系统版本请直接输入 2.4 GHz 网络名")
        }
        val granted = ContextCompat.checkSelfPermission(
            app,
            android.Manifest.permission.NEARBY_WIFI_DEVICES,
        ) == android.content.pm.PackageManager.PERMISSION_GRANTED
        if (!granted) throw IllegalStateException("需要允许附近的 Wi-Fi，才能列出网络")
        val manager = app.getSystemService(WifiManager::class.java)
            ?: throw IllegalStateException("这台手机没有 Wi-Fi")
        withTimeoutOrNull(4_000) { awaitResults(manager) } ?: read(manager)
    }

    @SuppressLint("MissingPermission", "DEPRECATION")
    private suspend fun awaitResults(manager: WifiManager): List<String> =
        suspendCancellableCoroutine { cont ->
            val once = AtomicBoolean(false)
            val receiver = object : BroadcastReceiver() {
                override fun onReceive(context: Context, intent: Intent) {
                    finish(this, once, manager, cont)
                }
            }
            app.registerReceiver(
                receiver,
                IntentFilter(WifiManager.SCAN_RESULTS_AVAILABLE_ACTION),
                Context.RECEIVER_NOT_EXPORTED,
            )
            cont.invokeOnCancellation { runCatching { app.unregisterReceiver(receiver) } }
            val started = runCatching { manager.startScan() }.getOrDefault(false)
            if (!started) finish(receiver, once, manager, cont)
        }

    @SuppressLint("MissingPermission")
    private fun finish(
        receiver: BroadcastReceiver,
        once: AtomicBoolean,
        manager: WifiManager,
        cont: CancellableContinuation<List<String>>,
    ) {
        if (!once.compareAndSet(false, true)) return
        runCatching { app.unregisterReceiver(receiver) }
        if (cont.isActive) cont.resume(read(manager))
    }

    @SuppressLint("MissingPermission", "DEPRECATION")
    private fun read(manager: WifiManager): List<String> {
        val results = runCatching { manager.scanResults }.getOrNull().orEmpty()
        return results
            .asSequence()
            .filter { it.frequency in 2400..2500 }
            .map { cleanSsid(it) }
            .filter { it.isNotBlank() && it != WifiManager.UNKNOWN_SSID }
            .distinct()
            .sorted()
            .take(20)
            .toList()
    }

    @Suppress("DEPRECATION")
    private fun cleanSsid(result: ScanResult): String {
        val raw = if (Build.VERSION.SDK_INT >= 33) {
            result.wifiSsid?.toString().orEmpty()
        } else {
            result.SSID.orEmpty()
        }
        var text = raw.trim()
        if (text.startsWith("SSID:", ignoreCase = true)) text = text.substringAfter(':').trim()
        if (text.length >= 2 && text.startsWith("\"") && text.endsWith("\"")) {
            text = text.substring(1, text.length - 1)
        }
        return text.trim()
    }
}
