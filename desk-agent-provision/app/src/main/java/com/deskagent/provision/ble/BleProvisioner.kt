package com.deskagent.provision.ble

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import android.os.ParcelUuid
import android.os.SystemClock
import com.deskagent.provision.protocol.BleIds
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.channels.ClosedReceiveChannelException
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.withTimeout
import java.util.UUID
import java.util.concurrent.atomic.AtomicReference
import kotlin.coroutines.cancellation.CancellationException

class BleException(message: String, val resync: Boolean = false) : Exception(message)

data class FoundBoard(
    val name: String,
    val address: String,
    val rssi: Int,
)

class BleProvisioner(context: Context) {
    private val app = context.applicationContext
    private val adapter: BluetoothAdapter? =
        app.getSystemService(BluetoothManager::class.java)?.adapter
    private val link = AtomicReference<Link?>(null)

    @Volatile
    private var onDrop: ((BleException) -> Unit)? = null

    @Volatile
    private var userClosed = false

    fun setOnDrop(listener: (BleException) -> Unit) {
        onDrop = listener
    }

    fun bluetoothOn(): Boolean = adapter?.isEnabled == true

    @SuppressLint("MissingPermission")
    fun scan(): Flow<List<FoundBoard>> = callbackFlow {
        val radio = adapter ?: throw BleException("这台手机没有蓝牙")
        if (!radio.isEnabled) throw BleException("蓝牙还没打开")
        val scanner = radio.bluetoothLeScanner ?: throw BleException("蓝牙还没打开")
        val found = LinkedHashMap<String, FoundBoard>()
        val callback = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                val board = result.toBoard() ?: return
                found[board.address] = board
                trySend(found.values.sortedByDescending { it.rssi })
            }

            override fun onBatchScanResults(results: MutableList<ScanResult>) {
                var changed = false
                for (result in results) {
                    val board = result.toBoard() ?: continue
                    found[board.address] = board
                    changed = true
                }
                if (changed) trySend(found.values.sortedByDescending { it.rssi })
            }

            override fun onScanFailed(errorCode: Int) {
                close(BleException(scanFailure(errorCode)))
            }
        }
        val filters = listOf(
            ScanFilter.Builder().setServiceUuid(ParcelUuid(BleIds.SERVICE)).build(),
            ScanFilter.Builder().setDeviceName(BleIds.NAME).build(),
        )
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()
        try {
            scanner.startScan(filters, settings, callback)
        } catch (e: SecurityException) {
            close(BleException("需要允许「附近设备」，才能扫描板子"))
            return@callbackFlow
        }
        awaitClose { runCatching { scanner.stopScan(callback) } }
    }

    @SuppressLint("MissingPermission")
    suspend fun connect(address: String) {
        disconnect()
        userClosed = false
        var last: BleException? = null
        repeat(2) { attempt ->
            try {
                connectOnce(address)
                return
            } catch (e: BleException) {
                disconnect()
                userClosed = false
                last = e
                if (!e.resync || attempt == 1) throw e
                delay(400)
            }
        }
        throw last ?: BleException("连接失败")
    }

    suspend fun send(line: String): String {
        val current = link.get() ?: throw BleException("还没有连接板子")
        return current.send(line)
    }

    @SuppressLint("MissingPermission")
    fun disconnect() {
        userClosed = true
        val current = link.getAndSet(null) ?: return
        current.fail(BleException("已断开"))
        runCatching { current.gatt.disconnect() }
        runCatching { current.gatt.close() }
    }

    @SuppressLint("MissingPermission")
    private suspend fun connectOnce(address: String) {
        val radio = adapter ?: throw BleException("这台手机没有蓝牙")
        if (!radio.isEnabled) throw BleException("蓝牙还没打开")
        val device = radio.getRemoteDevice(address)
        val callbacks = SessionCallbacks()
        val gatt = try {
            device.connectGatt(app, false, callbacks, BluetoothDevice.TRANSPORT_LE)
        } catch (e: SecurityException) {
            throw BleException("需要允许「附近设备」，才能连接板子")
        } ?: throw BleException("系统没有接受这次连接")
        var published = false
        try {
            withTimeout(12_000) { callbacks.connected.await() }
            val mtu = requestMtu(gatt, callbacks)
            withTimeout(8_000) {
                if (!gatt.discoverServices()) throw BleException("没有开始读取服务")
                val status = callbacks.services.await()
                if (status != BluetoothGatt.GATT_SUCCESS) {
                    throw BleException("没有读到服务（$status）")
                }
            }
            val service = gatt.getService(BleIds.SERVICE)
                ?: throw BleException("连上的设备不是这块看板")
            val incoming = service.getCharacteristic(BleIds.WRITE)
                ?: throw BleException("看板没有写入通道")
            val status = service.getCharacteristic(BleIds.STATUS)
                ?: throw BleException("看板没有状态通道")
            enableNotify(gatt, status, callbacks)
            gatt.requestConnectionPriority(BluetoothGatt.CONNECTION_PRIORITY_HIGH)
            link.set(Link(gatt, incoming, mtu, callbacks.notes, callbacks.writes))
            published = true
        } catch (e: TimeoutCancellationException) {
            throw BleException("连接超时，请靠近板子再试", resync = true)
        } catch (e: BleException) {
            throw e
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw BleException(e.message ?: "连接失败", resync = true)
        } finally {
            if (!published && link.get()?.gatt !== gatt) {
                runCatching { gatt.disconnect() }
                runCatching { gatt.close() }
            }
        }
    }

    @SuppressLint("MissingPermission")
    private suspend fun requestMtu(gatt: BluetoothGatt, callbacks: SessionCallbacks): Int {
        if (!gatt.requestMtu(247)) return 23
        return try {
            withTimeout(5_000) { callbacks.mtu.await() }
        } catch (e: TimeoutCancellationException) {
            23
        }
    }

    @SuppressLint("MissingPermission")
    private suspend fun enableNotify(
        gatt: BluetoothGatt,
        status: BluetoothGattCharacteristic,
        callbacks: SessionCallbacks,
    ) {
        if (!gatt.setCharacteristicNotification(status, true)) {
            throw BleException("打不开状态通知")
        }
        val descriptor = status.getDescriptor(CCCD)
            ?: throw BleException("状态通道没有通知开关")
        val started = if (Build.VERSION.SDK_INT >= 33) {
            gatt.writeDescriptor(descriptor, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE) ==
                BluetoothStatusCodes.SUCCESS
        } else {
            @Suppress("DEPRECATION")
            descriptor.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
            @Suppress("DEPRECATION")
            gatt.writeDescriptor(descriptor)
        }
        if (!started) throw BleException("没有打开状态通知")
        val result = try {
            withTimeout(4_000) { callbacks.descriptor.await() }
        } catch (e: TimeoutCancellationException) {
            throw BleException("状态通知没有打开", resync = true)
        }
        if (result != BluetoothGatt.GATT_SUCCESS) {
            throw BleException("状态通知被拒绝（$result）", resync = true)
        }
        delay(200)
    }

    private inner class SessionCallbacks : BluetoothGattCallback() {
        val connected = CompletableDeferred<Unit>()
        val mtu = CompletableDeferred<Int>()
        val services = CompletableDeferred<Int>()
        val descriptor = CompletableDeferred<Int>()
        val notes = Channel<String>(Channel.UNLIMITED)
        val writes = Channel<Int>(Channel.UNLIMITED)
        private var lastNote = ""
        private var lastNoteAt = 0L

        override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED && status == BluetoothGatt.GATT_SUCCESS) {
                connected.complete(Unit)
                return
            }
            if (newState != BluetoothProfile.STATE_DISCONNECTED && status == BluetoothGatt.GATT_SUCCESS) {
                return
            }
            val error = connectError(if (status == BluetoothGatt.GATT_SUCCESS) 0 else status)
            failSetup(error)
            val current = link.get()
            if (current != null && current.gatt === gatt && link.compareAndSet(current, null)) {
                current.fail(error)
                runCatching { gatt.close() }
                if (!userClosed) onDrop?.invoke(error)
            }
        }

        override fun onMtuChanged(gatt: BluetoothGatt, mtu: Int, status: Int) {
            if (status == BluetoothGatt.GATT_SUCCESS) this.mtu.complete(mtu) else this.mtu.complete(23)
        }

        override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
            services.complete(status)
        }

        override fun onDescriptorWrite(
            gatt: BluetoothGatt,
            descriptor: BluetoothGattDescriptor,
            status: Int,
        ) {
            this.descriptor.complete(status)
        }

        override fun onCharacteristicWrite(
            gatt: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
            status: Int,
        ) {
            if (characteristic.uuid == BleIds.WRITE) writes.trySend(status)
        }

        override fun onCharacteristicChanged(
            gatt: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
            value: ByteArray,
        ) {
            if (characteristic.uuid == BleIds.STATUS) pushNote(value)
        }

        @Suppress("DEPRECATION", "OVERRIDE_DEPRECATION")
        override fun onCharacteristicChanged(
            gatt: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
        ) {
            if (Build.VERSION.SDK_INT >= 33) return
            if (characteristic.uuid != BleIds.STATUS) return
            pushNote(characteristic.value ?: return)
        }

        private fun pushNote(value: ByteArray) {
            val text = value.toString(Charsets.UTF_8).trimEnd('\u0000').trim()
            val now = SystemClock.elapsedRealtime()
            if (text == lastNote && now - lastNoteAt < 40) return
            lastNote = text
            lastNoteAt = now
            notes.trySend(text)
        }

        private fun failSetup(error: BleException) {
            connected.completeExceptionally(error)
            mtu.completeExceptionally(error)
            services.completeExceptionally(error)
            descriptor.completeExceptionally(error)
            notes.close(error)
            writes.close(error)
        }
    }

    private class Link(
        val gatt: BluetoothGatt,
        private val write: BluetoothGattCharacteristic,
        private val mtu: Int,
        private val notes: Channel<String>,
        private val writes: Channel<Int>,
    ) {
        fun fail(error: BleException) {
            notes.close(error)
            writes.close(error)
        }

        @SuppressLint("MissingPermission")
        suspend fun send(line: String): String {
            val payload = (line + "\n").toByteArray(Charsets.UTF_8)
            val chunkSize = (mtu - 3).coerceIn(20, BleIds.CHUNK)
            var offset = 0
            while (offset < payload.size) {
                val end = minOf(offset + chunkSize, payload.size)
                writeChunk(payload.copyOfRange(offset, end))
                offset = end
            }
            return awaitNote()
        }

        @SuppressLint("MissingPermission")
        private suspend fun writeChunk(bytes: ByteArray) {
            val started = try {
                if (Build.VERSION.SDK_INT >= 33) {
                    gatt.writeCharacteristic(
                        write,
                        bytes,
                        BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT,
                    ) == BluetoothStatusCodes.SUCCESS
                } else {
                    @Suppress("DEPRECATION")
                    write.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
                    @Suppress("DEPRECATION")
                    write.value = bytes
                    @Suppress("DEPRECATION")
                    gatt.writeCharacteristic(write)
                }
            } catch (e: SecurityException) {
                throw BleException("附近设备权限被关掉了")
            }
            if (!started) throw BleException("这一包没有写出去", resync = true)
            val status = awaitWrite()
            if (status != BluetoothGatt.GATT_SUCCESS) {
                throw BleException("写入被拒绝（$status）", resync = true)
            }
        }

        private suspend fun awaitWrite(): Int = awaitChannel("板子没有确认写入") { writes.receive() }

        private suspend fun awaitNote(): String {
            val text = awaitChannel("板子没有在 4 秒内回复") { notes.receive() }
            if (text.isEmpty()) throw BleException("板子回了一条空消息", resync = true)
            return text
        }

        private suspend fun <T> awaitChannel(timeoutMessage: String, block: suspend () -> T): T {
            try {
                return withTimeout(4_000) { block() }
            } catch (e: TimeoutCancellationException) {
                throw BleException(timeoutMessage, resync = true)
            } catch (e: CancellationException) {
                throw e
            } catch (e: ClosedReceiveChannelException) {
                val cause = e.cause
                if (cause is BleException) throw cause
                throw BleException("蓝牙已断开", resync = true)
            } catch (e: BleException) {
                throw e
            }
        }
    }

    private fun ScanResult.toBoard(): FoundBoard? {
        val record = scanRecord
        val advertised = device.name ?: record?.deviceName
        val uuids = record?.serviceUuids?.map { it.uuid }.orEmpty()
        if (advertised != BleIds.NAME && BleIds.SERVICE !in uuids) return null
        val name = if (advertised.isNullOrBlank()) BleIds.NAME else advertised
        return FoundBoard(name, device.address, rssi)
    }

    private fun scanFailure(code: Int): String = when (code) {
        ScanCallback.SCAN_FAILED_ALREADY_STARTED -> "扫描已经在进行"
        ScanCallback.SCAN_FAILED_APPLICATION_REGISTRATION_FAILED -> "系统蓝牙正忙，稍后再扫"
        ScanCallback.SCAN_FAILED_INTERNAL_ERROR -> "蓝牙扫描出错"
        ScanCallback.SCAN_FAILED_FEATURE_UNSUPPORTED -> "这台手机不支持低功耗蓝牙扫描"
        ScanCallback.SCAN_FAILED_OUT_OF_HARDWARE_RESOURCES -> "蓝牙资源不够，先关掉其他扫描"
        ScanCallback.SCAN_FAILED_SCANNING_TOO_FREQUENTLY -> "扫描太频繁，等几秒再试"
        else -> "扫描失败（$code）"
    }

    private fun connectError(status: Int): BleException {
        val message = when (status) {
            133 -> "连接被系统中断，请靠近板子再试"
            8 -> "连接超时，请靠近板子再试"
            62 -> "蓝牙链路断了，请再连一次"
            0 -> "蓝牙已断开"
            else -> "连接失败（$status）"
        }
        return BleException(message, resync = true)
    }

    private companion object {
        val CCCD: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
    }
}
