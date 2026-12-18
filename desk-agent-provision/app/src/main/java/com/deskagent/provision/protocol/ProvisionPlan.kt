package com.deskagent.provision.protocol

import java.util.UUID

/**
 * 与固件 `wifi_setup.cpp` / `wifi_ble.cpp` 同一套约束。
 * 手机先在本地拒绝板子会拒绝的内容，避免写到一半才失败。
 */
object BleIds {
    const val NAME = "ESP_Codex_KANBan"
    val SERVICE: UUID = UUID.fromString("6b616e62-0001-4b4e-8a01-657370333273")
    val WRITE: UUID = UUID.fromString("6b616e62-0002-4b4e-8a01-657370333273")
    val STATUS: UUID = UUID.fromString("6b616e62-0003-4b4e-8a01-657370333273")
    const val CHUNK = 180
}

const val DEFAULT_RELAY_URL = "https://desk-relay.example/v1/snapshot"

const val URL_HINT =
    "必须是 https://主机/v1/snapshot。主机要带点；不带点时只能是 localhost，而且不能加端口。不能有空格、问号或 @。"

data class Step(
    val label: String,
    val wire: String,
    val progress: String,
    val quiet: Boolean = false,
)

data class FieldError(
    val ssid: String? = null,
    val password: String? = null,
    val url: String? = null,
    val token: String? = null,
    val ca: String? = null,
) {
    val any: Boolean
        get() = ssid != null || password != null || url != null || token != null || ca != null
}

sealed class Plan {
    data class Ready(val steps: List<Step>) : Plan()
    data class Invalid(val fields: FieldError) : Plan()
}

data class BoardStatus(
    val mode: String,
    val ssid: Boolean,
    val url: Boolean,
    val token: Boolean,
    val ca: Boolean,
)

object ProvisionPlan {
    fun wifi(ssid: String, password: String): Plan {
        val cleanSsid = ssid.trim()
        val fields = FieldError(
            ssid = ssidError(cleanSsid),
            password = passwordError(password),
        )
        if (fields.ssid != null || fields.password != null) return Plan.Invalid(fields)
        return Plan.Ready(wifiSteps(cleanSsid, password))
    }

    fun relay(url: String, token: String, ca: String): Plan {
        val cleanUrl = url.trim()
        val cleanToken = token.trim()
        val parsed = parseCa(ca)
        val fields = FieldError(
            url = urlError(cleanUrl),
            token = tokenError(cleanToken),
            ca = (parsed as? CaParse.Bad)?.message,
        )
        if (fields.url != null || fields.token != null || fields.ca != null) return Plan.Invalid(fields)
        return Plan.Ready(relaySteps(cleanUrl, cleanToken, (parsed as CaParse.Ok).lines))
    }

    fun caLineCount(raw: String): Int? = (parseCa(raw) as? CaParse.Ok)?.lines?.size
}

fun explain(reply: String): String = when {
    reply.startsWith("WERR need") -> "板子还缺这一步要的内容。连网络只需要网络名；切到 Wi-Fi 还要地址、令牌和证书"
    reply.startsWith("WERR url") -> "板子拒绝了这个中继地址"
    reply.startsWith("WERR token") -> "板子拒绝了这个读令牌"
    reply.startsWith("WERR ca") -> "板子拒绝了证书"
    reply.startsWith("WERR save") -> "板子没有把配置写进存储器"
    reply.startsWith("WERR line") -> "有一行超出长度或含有不允许的字符"
    reply.startsWith("WERR") -> "板子返回 $reply"
    else -> reply
}

fun replyLabel(reply: String): String = when (reply) {
    "WOK ssid" -> "网络名已写入"
    "WOK pass" -> "密码已写入"
    "WOK url" -> "中继地址已写入"
    "WOK token" -> "读令牌已写入"
    "WOK ca-begin" -> "开始写入证书"
    "WOK ca-line" -> "证书一行已写入"
    "WOK ca" -> "证书已收齐"
    "WOK saved" -> "已保存到板子"
    "WOK mode wifi" -> "已改走 Wi-Fi"
    "WOK mode usb" -> "已改回 USB"
    "WOK join" -> "已要求连接"
    else -> when {
        reply.startsWith("WSTAT") -> boardSummary(reply)
        reply.startsWith("WERR") -> explain(reply)
        else -> reply
    }
}

fun parseBoardStatus(reply: String): BoardStatus? {
    val match = STATUS_PATTERN.matchEntire(reply.trim()) ?: return null
    return BoardStatus(
        mode = match.groupValues[1],
        ssid = match.groupValues[2] == "1",
        url = match.groupValues[3] == "1",
        token = match.groupValues[4] == "1",
        ca = match.groupValues[5] == "1",
    )
}

private val STATUS_PATTERN =
    Regex("WSTAT mode=(wifi|usb) ssid=([01]) url=([01]) token=([01]) ca=([01])")

private fun boardSummary(reply: String): String {
    val board = parseBoardStatus(reply) ?: return reply
    val mode = if (board.mode == "wifi") "Wi-Fi" else "USB"
    fun flag(on: Boolean) = if (on) "有" else "无"
    return "模式 $mode，网络${flag(board.ssid)}，地址${flag(board.url)}，令牌${flag(board.token)}，证书${flag(board.ca)}"
}

private fun wifiSteps(ssid: String, password: String): List<Step> {
    val pass = if (password.isEmpty()) {
        Step("密码", "WCFG pass", "正在写入密码")
    } else {
        Step("密码", "WCFG pass $password", "正在写入密码")
    }
    return listOf(
        Step("网络名", "WCFG ssid $ssid", "正在写入网络名"),
        pass,
        Step("保存", "WCFG save", "正在保存网络"),
        Step("连接", "WCFG join", "正在连接路由器"),
        Step("状态", "WCFG show", "正在读取状态"),
    )
}

private fun relaySteps(url: String, token: String, caLines: List<String>): List<Step> {
    val out = mutableListOf<Step>()
    out += Step("地址", "WCFG url $url", "正在写入中继地址")
    out += Step("令牌", "WCFG token $token", "正在写入读令牌")
    out += Step("证书开始", "WCFG ca-begin", "正在写入证书")
    caLines.forEachIndexed { index, line ->
        out += Step(
            label = "证书第 ${index + 1} 行",
            wire = line,
            progress = "正在写入证书 ${index + 1}/${caLines.size}",
            quiet = true,
        )
    }
    out += Step("证书结束", "WCFG ca-end", "正在确认证书")
    out += Step("保存", "WCFG save", "正在保存中继")
    out += Step("状态", "WCFG show", "正在读取状态")
    return out
}

private sealed class CaParse {
    data class Ok(val lines: List<String>) : CaParse()
    data class Bad(val message: String) : CaParse()
}

private fun parseCa(raw: String): CaParse {
    val all = raw.replace("\r\n", "\n").replace('\r', '\n')
        .lineSequence()
        .map { it.trim() }
        .filter { it.isNotEmpty() }
        .toList()
    if (all.isEmpty()) return CaParse.Bad("请贴上 PEM 证书")
    val begin = all.indexOfFirst { "BEGIN CERTIFICATE" in it }
    val end = all.indexOfLast { "END CERTIFICATE" in it }
    if (begin < 0 || end < begin) {
        return CaParse.Bad("证书里要有 BEGIN CERTIFICATE 和 END CERTIFICATE")
    }
    val lines = all.subList(begin, end + 1)
    var total = 0
    for ((index, line) in lines.withIndex()) {
        val row = index + 1
        if (line.startsWith("WCFG")) return CaParse.Bad("证书第 $row 行不能以 WCFG 开头")
        if (line.length > 80) return CaParse.Bad("证书第 $row 行超过 80 个字符")
        if (line.any { !pemChar(it) }) return CaParse.Bad("证书第 $row 行有不能写入的字符")
        total += line.toByteArray(Charsets.UTF_8).size + 1
        if (total > 3071) return CaParse.Bad("证书太长，板子最多收 3071 字节")
    }
    return CaParse.Ok(lines)
}

private fun pemChar(ch: Char): Boolean {
    return ch in 'A'..'Z' || ch in 'a'..'z' || ch in '0'..'9' ||
        ch == '+' || ch == '/' || ch == '=' || ch == '-' || ch == ' '
}

private fun ssidError(ssid: String): String? {
    if (ssid.isEmpty()) return "请填写 Wi-Fi 名称"
    val bytes = ssid.toByteArray(Charsets.UTF_8)
    if (bytes.size > 32) return "网络名最多 32 字节"
    if (bytes.any { byte ->
            val value = byte.toInt() and 0xFF
            value < 0x20 || value == 0x7F
        }
    ) {
        return "网络名不能包含控制字符"
    }
    return null
}

private fun passwordError(password: String): String? {
    if (password.length > 64) return "密码最多 64 个字符"
    if (password.any { it < ' ' || it > '~' }) return "密码只能使用英文、数字和符号"
    return null
}

private fun tokenError(token: String): String? {
    if (token.isEmpty()) return "请填写读令牌"
    if (token.length < 16 || token.length > 96) return "读令牌需要 16 到 96 位"
    if (token.any { it <= ' ' || it > '~' }) return "读令牌只能使用英文、数字和符号，不能有空格"
    return null
}

private fun urlError(url: String): String? {
    if (url.length < 20 || url.length > 160 || !url.startsWith("https://")) return URL_HINT
    if ('@' in url || '?' in url || ' ' in url) return URL_HINT
    if (url.any { it <= '\u0020' || it.code >= 0x7f }) return URL_HINT
    val rest = url.removePrefix("https://")
    val slash = rest.indexOf('/')
    if (slash <= 0) return URL_HINT
    val host = rest.substring(0, slash)
    val path = rest.substring(slash)
    if (path != "/v1/snapshot") return URL_HINT
    if (host.startsWith("localhost:")) return "localhost 不能带端口，请改成 127.0.0.1"
    if (!host.contains('.') && host != "localhost") return URL_HINT
    return null
}
