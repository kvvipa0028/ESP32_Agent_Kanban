package com.deskagent.provision.ui

import android.app.Application
import android.bluetooth.BluetoothAdapter
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.deskagent.provision.ble.BleException
import com.deskagent.provision.ble.BleProvisioner
import com.deskagent.provision.ble.FoundBoard
import com.deskagent.provision.protocol.BleIds
import com.deskagent.provision.protocol.BoardStatus
import com.deskagent.provision.protocol.DEFAULT_RELAY_URL
import com.deskagent.provision.protocol.FieldError
import com.deskagent.provision.protocol.Plan
import com.deskagent.provision.protocol.ProvisionPlan
import com.deskagent.provision.protocol.Step
import com.deskagent.provision.protocol.parseBoardStatus
import com.deskagent.provision.protocol.replyLabel
import com.deskagent.provision.wifi.WifiCatalog
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

data class LogLine(val text: String, val good: Boolean)

data class ProvisionUiState(
    val bluetoothOn: Boolean = false,
    val bluetoothPermission: Boolean = false,
    val wifiPermission: Boolean = false,
    val canListWifi: Boolean = false,
    val scanning: Boolean = false,
    val scanNote: String? = null,
    val devices: List<FoundBoard> = emptyList(),
    val connecting: Boolean = false,
    val pendingAddress: String? = null,
    val connectedAddress: String? = null,
    val connectedName: String? = null,
    val ssid: String = "",
    val password: String = "",
    val url: String = DEFAULT_RELAY_URL,
    val token: String = "",
    val ca: String = "",
    val fieldError: FieldError = FieldError(),
    val wifiNetworks: List<String> = emptyList(),
    val wifiScanning: Boolean = false,
    val busy: Boolean = false,
    val statusText: String = "",
    val banner: String? = null,
    val bannerIsError: Boolean = false,
    val log: List<LogLine> = emptyList(),
    val board: BoardStatus? = null,
)

class ProvisionViewModel(app: Application) : AndroidViewModel(app) {
    private val ble = BleProvisioner(app)
    private val wifi = WifiCatalog(app)
    private val _state = MutableStateFlow(ProvisionUiState())
    val state: StateFlow<ProvisionUiState> = _state.asStateFlow()
    private var scanJob: Job? = null
    private var work: Job? = null

    private val bluetoothReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action != BluetoothAdapter.ACTION_STATE_CHANGED) return
            val on = intent.getIntExtra(
                BluetoothAdapter.EXTRA_STATE,
                BluetoothAdapter.STATE_OFF,
            ) == BluetoothAdapter.STATE_ON
            if (on) {
                _state.update { it.copy(bluetoothOn = true) }
            } else {
                ble.disconnect()
                _state.update {
                    it.copy(
                        bluetoothOn = false,
                        connectedAddress = null,
                        connectedName = null,
                        connecting = false,
                        pendingAddress = null,
                    )
                }
            }
        }
    }

    init {
        ble.setOnDrop { error ->
            _state.update {
                val keep = it.banner != null
                it.copy(
                    connectedAddress = null,
                    connectedName = null,
                    connecting = false,
                    pendingAddress = null,
                    banner = if (keep) it.banner else (error.message ?: "蓝牙已断开"),
                    bannerIsError = if (keep) it.bannerIsError else true,
                )
            }
        }
        val filter = IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED)
        if (Build.VERSION.SDK_INT >= 33) {
            app.registerReceiver(bluetoothReceiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            app.registerReceiver(bluetoothReceiver, filter)
        }
        refresh()
    }

    fun refresh() {
        val app = getApplication<Application>()
        val bluetooth = granted(app, android.Manifest.permission.BLUETOOTH_SCAN) &&
            granted(app, android.Manifest.permission.BLUETOOTH_CONNECT)
        val wifiGranted = Build.VERSION.SDK_INT < 33 ||
            granted(app, android.Manifest.permission.NEARBY_WIFI_DEVICES)
        _state.update {
            it.copy(
                bluetoothOn = ble.bluetoothOn(),
                bluetoothPermission = bluetooth,
                wifiPermission = wifiGranted,
                canListWifi = Build.VERSION.SDK_INT >= 33,
            )
        }
    }

    fun showBanner(text: String, error: Boolean) {
        _state.update { it.copy(banner = text, bannerIsError = error) }
    }

    fun onSsidChange(value: String) = edit { it.copy(ssid = value, fieldError = it.fieldError.copy(ssid = null)) }

    fun onPasswordChange(value: String) =
        edit { it.copy(password = value, fieldError = it.fieldError.copy(password = null)) }

    fun onUrlChange(value: String) = edit { it.copy(url = value, fieldError = it.fieldError.copy(url = null)) }

    fun onTokenChange(value: String) =
        edit { it.copy(token = value, fieldError = it.fieldError.copy(token = null)) }

    fun onCaChange(value: String) = edit { it.copy(ca = value, fieldError = it.fieldError.copy(ca = null)) }

    fun scan() {
        val current = _state.value
        if (current.scanning || current.busy || current.connecting) return
        if (!current.bluetoothPermission) {
            showBanner("需要允许「附近设备」，才能扫描板子", true)
            return
        }
        if (!current.bluetoothOn) {
            showBanner("请先打开蓝牙", true)
            return
        }
        scanJob = viewModelScope.launch {
            _state.update { it.copy(scanning = true, devices = emptyList(), scanNote = null, banner = null) }
            try {
                withTimeoutOrNull(8_000) {
                    ble.scan().collect { found ->
                        _state.update { it.copy(devices = found) }
                    }
                }
                _state.update {
                    it.copy(
                        scanNote = if (it.devices.isEmpty() && it.banner == null) {
                            "没有找到 ${BleIds.NAME}。确认板子已上电，并且就在旁边。"
                        } else {
                            null
                        },
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(banner = e.message ?: "扫描失败", bannerIsError = true) }
            } finally {
                _state.update { it.copy(scanning = false) }
            }
        }
    }

    fun connect(address: String) {
        val current = _state.value
        if (current.busy || current.connecting) return
        if (!current.bluetoothPermission || !current.bluetoothOn) {
            showBanner("请先允许附近设备并打开蓝牙", true)
            return
        }
        viewModelScope.launch {
            _state.update {
                it.copy(connecting = true, pendingAddress = address, banner = null, scanning = false)
            }
            try {
                scanJob?.cancelAndJoin()
                delay(200)
                ble.connect(address)
                val name = _state.value.devices.firstOrNull { it.address == address }?.name ?: BleIds.NAME
                _state.update {
                    it.copy(
                        connectedAddress = address,
                        connectedName = name,
                        banner = "已连接 $name",
                        bannerIsError = false,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update {
                    it.copy(
                        banner = e.message ?: "连接失败",
                        bannerIsError = true,
                        connectedAddress = null,
                        connectedName = null,
                    )
                }
            } finally {
                _state.update { it.copy(connecting = false, pendingAddress = null) }
            }
        }
    }

    fun disconnect() {
        val running = work
        work = null
        viewModelScope.launch {
            running?.cancelAndJoin()
            scanJob?.cancelAndJoin()
            ble.disconnect()
            _state.update {
                it.copy(
                    busy = false,
                    connecting = false,
                    pendingAddress = null,
                    connectedAddress = null,
                    connectedName = null,
                    statusText = "",
                    scanning = false,
                    banner = "已断开",
                    bannerIsError = false,
                )
            }
        }
    }

    fun scanWifi() {
        if (_state.value.wifiScanning) return
        viewModelScope.launch {
            _state.update { it.copy(wifiScanning = true) }
            try {
                val list = wifi.load()
                _state.update {
                    it.copy(
                        wifiNetworks = list,
                        banner = if (list.isEmpty()) "没有扫到 2.4 GHz 网络，可以直接输入名称" else null,
                        bannerIsError = false,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(banner = e.message ?: "没有读到 Wi-Fi 列表", bannerIsError = true) }
            } finally {
                _state.update { it.copy(wifiScanning = false) }
            }
        }
    }

    fun provisionWifi() {
        val current = _state.value
        if (!ensureReady("先连接板子")) return
        when (val plan = ProvisionPlan.wifi(current.ssid, current.password)) {
            is Plan.Invalid -> _state.update {
                it.copy(fieldError = plan.fields, banner = "网络名或密码不对", bannerIsError = true)
            }
            is Plan.Ready -> run(
                plan.steps,
                "网络已保存，这一次会去连路由器。中继没有改。只配了网络时，重启后不会自己连上。",
                clearPassword = true,
            )
        }
    }

    fun provisionRelay() {
        val current = _state.value
        if (!ensureReady("先连接板子")) return
        when (val plan = ProvisionPlan.relay(current.url, current.token, current.ca)) {
            is Plan.Invalid -> _state.update {
                it.copy(fieldError = plan.fields, banner = "中继地址、令牌或证书不对", bannerIsError = true)
            }
            is Plan.Ready -> run(
                plan.steps,
                "中继已保存，网络名和密码没有改。板子上还没有网络名时，保存会被拒绝。要现在拉数据，再点「切到 Wi-Fi」。",
                clearToken = true,
            )
        }
    }

    fun query() = run(listOf(Step("状态", "WCFG show", "正在读取状态")), "状态已更新")

    fun useWifi() = run(
        listOf(Step("切换", "WCFG mode wifi", "正在切到 Wi-Fi")),
        "已让板子改走 Wi-Fi。",
    )

    fun useUsb() = run(
        listOf(Step("切换", "WCFG mode usb", "正在切回 USB")),
        "已改回 USB。这只影响这一次上电；下次重启如果四项还在，板子会自己再走 Wi-Fi。",
    )

    override fun onCleared() {
        work?.cancel()
        scanJob?.cancel()
        ble.disconnect()
        runCatching { getApplication<Application>().unregisterReceiver(bluetoothReceiver) }
        super.onCleared()
    }

    private fun ensureReady(message: String): Boolean {
        if (_state.value.busy) return false
        if (_state.value.connectedAddress == null) {
            showBanner(message, true)
            return false
        }
        return true
    }

    private fun run(
        steps: List<Step>,
        success: String,
        clearPassword: Boolean = false,
        clearToken: Boolean = false,
    ) {
        if (_state.value.connectedAddress == null) {
            showBanner("先连接板子", true)
            return
        }
        if (_state.value.busy) return
        _state.update { it.copy(busy = true, banner = null, fieldError = FieldError(), statusText = "") }
        work = viewModelScope.launch {
            scanJob?.cancelAndJoin()
            try {
                for (step in steps) {
                    _state.update { it.copy(statusText = step.progress) }
                    val reply = ble.send(step.wire)
                    val good = reply.startsWith("WOK") || reply.startsWith("WSTAT")
                    if (!step.quiet || !good) appendLog(replyLabel(reply), good)
                    parseBoardStatus(reply)?.let { board ->
                        _state.update { it.copy(board = board) }
                    }
                    if (reply.startsWith("WERR")) {
                        _state.update { it.copy(banner = replyLabel(reply), bannerIsError = true) }
                        return@launch
                    }
                }
                _state.update {
                    it.copy(
                        banner = success,
                        bannerIsError = false,
                        password = if (clearPassword) "" else it.password,
                        token = if (clearToken) "" else it.token,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                val drop = e is BleException && e.resync
                if (drop) ble.disconnect()
                _state.update {
                    it.copy(
                        banner = e.message ?: "没有写完",
                        bannerIsError = true,
                        connectedAddress = if (drop) null else it.connectedAddress,
                        connectedName = if (drop) null else it.connectedName,
                    )
                }
            } finally {
                _state.update { it.copy(busy = false, statusText = "") }
            }
        }
    }

    private fun appendLog(text: String, good: Boolean) {
        _state.update { it.copy(log = (it.log + LogLine(text, good)).takeLast(80)) }
    }

    private fun edit(block: (ProvisionUiState) -> ProvisionUiState) {
        _state.update(block)
    }

    private fun granted(app: Application, permission: String): Boolean {
        return ContextCompat.checkSelfPermission(app, permission) == PackageManager.PERMISSION_GRANTED
    }
}
