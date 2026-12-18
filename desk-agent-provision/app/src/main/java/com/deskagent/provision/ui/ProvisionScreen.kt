package com.deskagent.provision.ui

import android.bluetooth.BluetoothAdapter
import android.content.ContentResolver
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.deskagent.provision.ble.FoundBoard
import com.deskagent.provision.protocol.BleIds
import com.deskagent.provision.protocol.BoardStatus
import com.deskagent.provision.protocol.ProvisionPlan
import java.io.ByteArrayOutputStream

data class ProvisionActions(
    val requestBluetooth: () -> Unit = {},
    val enableBluetooth: () -> Unit = {},
    val scan: () -> Unit = {},
    val connect: (String) -> Unit = {},
    val disconnect: () -> Unit = {},
    val scanWifi: () -> Unit = {},
    val requestWifi: () -> Unit = {},
    val importCa: () -> Unit = {},
    val provisionWifi: () -> Unit = {},
    val provisionRelay: () -> Unit = {},
    val query: () -> Unit = {},
    val useWifi: () -> Unit = {},
    val useUsb: () -> Unit = {},
    val ssid: (String) -> Unit = {},
    val password: (String) -> Unit = {},
    val url: (String) -> Unit = {},
    val token: (String) -> Unit = {},
    val ca: (String) -> Unit = {},
)

@Composable
fun ProvisionScreen(model: ProvisionViewModel) {
    val state by model.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    DisposableEffect(owner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) model.refresh()
        }
        owner.lifecycle.addObserver(observer)
        onDispose { owner.lifecycle.removeObserver(observer) }
    }
    val blePermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions(),
    ) { granted ->
        model.refresh()
        if (granted.values.all { it }) model.scan()
        else model.showBanner("没有「附近设备」权限就扫不到板子", true)
    }
    val bleEnable = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult(),
    ) { model.refresh() }
    val wifiPermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        model.refresh()
        if (granted) model.scanWifi()
        else model.showBanner("没有附近 Wi-Fi 权限时，请直接输入网络名", false)
    }
    val pickCa = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        val text = runCatching { readTextLimited(context.contentResolver, uri) }.getOrElse {
            model.showBanner(it.message ?: "没有读到证书", true)
            return@rememberLauncherForActivityResult
        }
        model.onCaChange(text)
    }
    ProvisionContent(
        state = state,
        actions = ProvisionActions(
            requestBluetooth = {
                blePermission.launch(
                    arrayOf(
                        android.Manifest.permission.BLUETOOTH_SCAN,
                        android.Manifest.permission.BLUETOOTH_CONNECT,
                    ),
                )
            },
            enableBluetooth = {
                bleEnable.launch(Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE))
            },
            scan = model::scan,
            connect = model::connect,
            disconnect = model::disconnect,
            scanWifi = model::scanWifi,
            requestWifi = { wifiPermission.launch(android.Manifest.permission.NEARBY_WIFI_DEVICES) },
            importCa = { pickCa.launch("*/*") },
            provisionWifi = model::provisionWifi,
            provisionRelay = model::provisionRelay,
            query = model::query,
            useWifi = model::useWifi,
            useUsb = model::useUsb,
            ssid = model::onSsidChange,
            password = model::onPasswordChange,
            url = model::onUrlChange,
            token = model::onTokenChange,
            ca = model::onCaChange,
        ),
    )
}

@Composable
fun ProvisionContent(state: ProvisionUiState, actions: ProvisionActions) {
    val scroll = rememberScrollState()
    Scaffold { padding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .imePadding(),
            contentAlignment = Alignment.TopCenter,
        ) {
            Column(
                modifier = Modifier
                    .widthIn(max = 640.dp)
                    .fillMaxWidth()
                    .verticalScroll(scroll)
                    .padding(horizontal = 20.dp, vertical = 16.dp),
                verticalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                Text("看板配网", style = MaterialTheme.typography.headlineMedium)
                Text(
                    "配网和配中继分开写，一次只改你点的那一项。令牌只经蓝牙写到板子，应用本身不联网。",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                state.banner?.let { Banner(it, state.bannerIsError) }
                if (state.busy) {
                    LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                    if (state.statusText.isNotEmpty()) Text(state.statusText)
                }
                BoardCard(state, actions)
                WifiCard(state, actions)
                RelayCard(state, actions)
                ActionCard(state, actions)
                LogCard(state)
            }
        }
    }
}

@Composable
private fun BoardCard(state: ProvisionUiState, actions: ProvisionActions) {
    SectionCard("板子") {
        val scanLabel = when {
            state.scanning -> "扫描中"
            !state.bluetoothPermission -> "允许附近设备"
            !state.bluetoothOn -> "打开蓝牙"
            else -> "扫描板子"
        }
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Button(
                onClick = {
                    when {
                        !state.bluetoothPermission -> actions.requestBluetooth()
                        !state.bluetoothOn -> actions.enableBluetooth()
                        else -> actions.scan()
                    }
                },
                enabled = !state.busy && !state.connecting,
            ) {
                Text(scanLabel)
            }
            if (state.scanning || state.connecting) {
                CircularProgressIndicator(modifier = Modifier.size(22.dp), strokeWidth = 2.dp)
            }
        }
        state.scanNote?.let {
            Text(it, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
        }
        if (state.devices.isEmpty() && !state.scanning && state.scanNote == null) {
            Text(
                "先扫描。板子广播名是 ${BleIds.NAME}。",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        state.devices.forEach { device ->
            DeviceRow(
                device = device,
                selected = device.address == state.connectedAddress,
                pending = device.address == state.pendingAddress,
                enabled = !state.busy && !state.connecting,
                onClick = { actions.connect(device.address) },
            )
        }
        if (state.connectedAddress != null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "已连接 ${state.connectedName ?: BleIds.NAME}",
                    modifier = Modifier.weight(1f),
                    style = MaterialTheme.typography.bodyLarge,
                )
                TextButton(onClick = actions.disconnect, enabled = !state.busy) { Text("断开") }
            }
        }
    }
}

@Composable
private fun DeviceRow(
    device: FoundBoard,
    selected: Boolean,
    pending: Boolean,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        enabled = enabled,
        shape = androidx.compose.foundation.shape.RoundedCornerShape(12.dp),
        color = if (selected) {
            MaterialTheme.colorScheme.primaryContainer
        } else {
            MaterialTheme.colorScheme.surfaceContainerHigh
        },
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(device.name, style = MaterialTheme.typography.titleMedium)
                Text(
                    if (pending) "正在连接" else signal(device.rssi),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.bodyMedium,
                )
            }
            Text(
                if (selected) "已连接" else "连接",
                color = MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.labelLarge,
            )
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun WifiCard(state: ProvisionUiState, actions: ProvisionActions) {
    SectionCard("Wi-Fi") {
        Text(
            "只写网络名和密码，不改中继。板子只连 2.4 GHz。开放网络把密码留空。",
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        OutlinedTextField(
            value = state.ssid,
            onValueChange = actions.ssid,
            modifier = Modifier.fillMaxWidth(),
            label = { Text("网络名") },
            supportingText = state.fieldError.ssid?.let { { Text(it) } },
            isError = state.fieldError.ssid != null,
            singleLine = true,
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Next),
        )
        var showPassword by remember { mutableStateOf(false) }
        OutlinedTextField(
            value = state.password,
            onValueChange = actions.password,
            modifier = Modifier.fillMaxWidth(),
            label = { Text("密码") },
            supportingText = state.fieldError.password?.let { { Text(it) } },
            isError = state.fieldError.password != null,
            singleLine = true,
            visualTransformation = if (showPassword) VisualTransformation.None else PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Next),
            trailingIcon = {
                TextButton(onClick = { showPassword = !showPassword }) {
                    Text(if (showPassword) "隐藏" else "显示")
                }
            },
        )
        if (state.canListWifi) {
            OutlinedButton(
                onClick = { if (state.wifiPermission) actions.scanWifi() else actions.requestWifi() },
                enabled = !state.wifiScanning && !state.busy,
            ) {
                Text(if (state.wifiScanning) "正在列出网络" else "列出 2.4 GHz 网络")
            }
        }
        if (state.wifiNetworks.isNotEmpty()) {
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                state.wifiNetworks.forEach { name ->
                    FilterChip(
                        selected = name == state.ssid,
                        onClick = { actions.ssid(name) },
                        label = { Text(name) },
                    )
                }
            }
        }
        Button(
            onClick = actions.provisionWifi,
            enabled = state.connectedAddress != null && !state.busy && !state.connecting,
            modifier = Modifier.fillMaxWidth().height(52.dp),
        ) {
            Text("写入网络")
        }
    }
}

@Composable
private fun RelayCard(state: ProvisionUiState, actions: ProvisionActions) {
    val lines = ProvisionPlan.caLineCount(state.ca)
    SectionCard("中继") {
        Text(
            "只写地址、读令牌和证书，不改网络。板子上还没有网络名时，保存会被拒绝。",
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        OutlinedTextField(
            value = state.url,
            onValueChange = actions.url,
            modifier = Modifier.fillMaxWidth(),
            label = { Text("中继地址") },
            supportingText = state.fieldError.url?.let { { Text(it) } },
            isError = state.fieldError.url != null,
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next),
        )
        var showToken by remember { mutableStateOf(false) }
        OutlinedTextField(
            value = state.token,
            onValueChange = actions.token,
            modifier = Modifier.fillMaxWidth(),
            label = { Text("读令牌") },
            supportingText = state.fieldError.token?.let { { Text(it) } },
            isError = state.fieldError.token != null,
            singleLine = true,
            visualTransformation = if (showToken) VisualTransformation.None else PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Next),
            trailingIcon = {
                TextButton(onClick = { showToken = !showToken }) {
                    Text(if (showToken) "隐藏" else "显示")
                }
            },
        )
        OutlinedTextField(
            value = state.ca,
            onValueChange = actions.ca,
            modifier = Modifier.fillMaxWidth(),
            label = { Text("证书 PEM") },
            supportingText = {
                Text(state.fieldError.ca ?: lines?.let { "将写入 $it 行" } ?: "只发送 BEGIN 到 END 之间的行")
            },
            isError = state.fieldError.ca != null,
            minLines = 5,
            textStyle = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
        )
        OutlinedButton(onClick = actions.importCa, enabled = !state.busy) { Text("导入 PEM") }
        Button(
            onClick = actions.provisionRelay,
            enabled = state.connectedAddress != null && !state.busy && !state.connecting,
            modifier = Modifier.fillMaxWidth().height(52.dp),
        ) {
            Text("写入中继")
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ActionCard(state: ProvisionUiState, actions: ProvisionActions) {
    val linked = state.connectedAddress != null
    SectionCard("切换") {
        Text(
            "切到 Wi-Fi 要网络和中继都已经在板子上。切回 USB 只影响这一次上电。",
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            OutlinedButton(onClick = actions.query, enabled = linked && !state.busy) { Text("查询状态") }
            OutlinedButton(onClick = actions.useWifi, enabled = linked && !state.busy) { Text("切到 Wi-Fi") }
            OutlinedButton(onClick = actions.useUsb, enabled = linked && !state.busy) { Text("切回 USB") }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun LogCard(state: ProvisionUiState) {
    SectionCard("板子回复") {
        state.board?.let { board ->
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                StatusPill("模式", if (board.mode == "wifi") "Wi-Fi" else "USB")
                StatusPill("网络", if (board.ssid) "有" else "无")
                StatusPill("地址", if (board.url) "有" else "无")
                StatusPill("令牌", if (board.token) "有" else "无")
                StatusPill("证书", if (board.ca) "有" else "无")
            }
        }
        if (state.log.isEmpty()) {
            Text("回复会显示在这里，不会出现密码或令牌。", color = MaterialTheme.colorScheme.onSurfaceVariant)
        } else {
            state.log.forEach { line ->
                Text(
                    line.text,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 13.sp,
                    color = if (line.good) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.error,
                )
            }
        }
    }
}

@Composable
private fun SectionCard(title: String, content: @Composable () -> Unit) {
    Card(
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainer),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
        shape = androidx.compose.foundation.shape.RoundedCornerShape(18.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            content()
        }
    }
}

@Composable
private fun Banner(text: String, error: Boolean) {
    Surface(
        color = if (error) MaterialTheme.colorScheme.errorContainer else MaterialTheme.colorScheme.primaryContainer,
        shape = androidx.compose.foundation.shape.RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Text(
            text,
            modifier = Modifier.padding(14.dp),
            color = if (error) {
                MaterialTheme.colorScheme.onErrorContainer
            } else {
                MaterialTheme.colorScheme.onPrimaryContainer
            },
        )
    }
}

@Composable
private fun StatusPill(label: String, value: String) {
    Surface(
        shape = androidx.compose.foundation.shape.RoundedCornerShape(999.dp),
        color = MaterialTheme.colorScheme.surfaceContainerHigh,
    ) {
        Text(
            "$label $value",
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
            style = MaterialTheme.typography.labelMedium,
        )
    }
}

private fun signal(rssi: Int): String = when {
    rssi >= -60 -> "信号强"
    rssi >= -75 -> "信号中"
    else -> "信号弱"
}

private fun readTextLimited(resolver: ContentResolver, uri: Uri): String {
    resolver.openInputStream(uri)?.use { input ->
        val out = ByteArrayOutputStream()
        val buffer = ByteArray(4096)
        var total = 0
        while (true) {
            val count = input.read(buffer)
            if (count < 0) break
            total += count
            if (total > 16 * 1024) error("证书文件太大")
            out.write(buffer, 0, count)
        }
        return out.toByteArray().toString(Charsets.UTF_8)
    } ?: error("没有读到证书")
}

@Preview(showBackground = true, widthDp = 390, heightDp = 844)
@Composable
private fun ProvisionPreview() {
    ProvisionTheme {
        ProvisionContent(
            state = ProvisionUiState(
                bluetoothOn = true,
                bluetoothPermission = true,
                canListWifi = true,
                devices = listOf(FoundBoard(BleIds.NAME, "AA:BB:CC:DD:EE:FF", -58)),
                connectedName = BleIds.NAME,
                connectedAddress = "AA:BB:CC:DD:EE:FF",
                ssid = "lab",
                board = BoardStatus("usb", ssid = true, url = false, token = false, ca = false),
            ),
            actions = ProvisionActions(),
        )
    }
}
