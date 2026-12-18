package com.deskagent.provision.protocol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ProvisionPlanTest {
    @Test
    fun wifiAndRelayAreSeparateSequences() {
        val wifi = wifiPlan(ssid = "lab", password = "secret")
        assertEquals(
            listOf(
                "WCFG ssid lab",
                "WCFG pass secret",
                "WCFG save",
                "WCFG join",
                "WCFG show",
            ),
            wifi.steps.map { it.wire },
        )
        assertFalse(wifi.steps.any { it.wire.startsWith("WCFG url") || it.wire.startsWith("WCFG token") })
        assertFalse(wifi.steps.any { it.label.contains("secret") || it.progress.contains("secret") })

        val relay = relayPlan()
        assertEquals(
            listOf(
                "WCFG url $DEFAULT_RELAY_URL",
                "WCFG token 1234567890abcdef",
                "WCFG ca-begin",
                "-----BEGIN CERTIFICATE-----",
                BODY,
                "-----END CERTIFICATE-----",
                "WCFG ca-end",
                "WCFG save",
                "WCFG show",
            ),
            relay.steps.map { it.wire },
        )
        assertTrue(relay.steps.single { it.wire == BODY }.quiet)
        assertFalse(relay.steps.any { it.wire.startsWith("WCFG ssid") || it.wire.startsWith("WCFG pass") || it.wire == "WCFG join" })
        assertFalse(relay.steps.any { it.label.contains("1234567890abcdef") })
    }

    @Test
    fun emptyPasswordUsesTheBareCommandAndKeepsInternalSpaces() {
        val open = wifiPlan(password = "")
        assertEquals("WCFG pass", open.steps[1].wire)
        val spaced = wifiPlan(ssid = " my net ", password = "a b")
        assertEquals("WCFG ssid my net", spaced.steps[0].wire)
        assertEquals("WCFG pass a b", spaced.steps[1].wire)
    }

    @Test
    fun rejectsSecretsTheBoardWouldReject() {
        assertEquals("网络名最多 32 字节", wifiInvalid(ssid = "a".repeat(33)).ssid)
        assertEquals("请填写 Wi-Fi 名称", wifiInvalid(ssid = " ").ssid)
        wifiPlan(ssid = "网".repeat(10))
        assertEquals("网络名最多 32 字节", wifiInvalid(ssid = "网".repeat(11)).ssid)
        assertEquals("密码只能使用英文、数字和符号", wifiInvalid(password = "密码").password)
        wifiPlan(password = "a".repeat(64))
        assertEquals("密码最多 64 个字符", wifiInvalid(password = "a".repeat(65)).password)
        assertNull(wifiInvalid(ssid = "a".repeat(33)).url)
        assertEquals("读令牌需要 16 到 96 位", relayInvalid(token = "a".repeat(15)).token)
        assertEquals(
            "读令牌只能使用英文、数字和符号，不能有空格",
            relayInvalid(token = "a".repeat(8) + " " + "b".repeat(8)).token,
        )
        assertEquals(URL_HINT, relayInvalid(url = "http://relay.example/v1/snapshot").url)
        assertEquals(URL_HINT, relayInvalid(url = "https://relay.example/v1/snapshot?x=1").url)
        assertEquals("localhost 不能带端口，请改成 127.0.0.1", relayInvalid(url = "https://localhost:8787/v1/snapshot").url)
        relayPlan(url = "https://localhost/v1/snapshot")
        relayPlan(url = "https://127.0.0.1:8787/v1/snapshot")
        assertNull(relayInvalid(token = "short").ssid)
    }

    @Test
    fun certificateMustBeAShortPemBlock() {
        val wrapped = relayPlan(
            ca = """
                说明文字
                $SAMPLE
                结束
            """.trimIndent(),
        )
        assertEquals(SAMPLE.lines().map { it.trim() }, wrapped.steps.map { it.wire }.subList(3, 6))
        assertTrue(relayInvalid(ca = SAMPLE.replace(BODY, "not:pem")).ca!!.contains("不能写入"))
        assertTrue(relayInvalid(ca = "只是一段文字").ca!!.contains("BEGIN CERTIFICATE"))
        val longLine = "A".repeat(81)
        val tooWide = """
            -----BEGIN CERTIFICATE-----
            $longLine
            -----END CERTIFICATE-----
        """.trimIndent()
        assertTrue(relayInvalid(ca = tooWide).ca!!.contains("80"))
        val fat = buildString {
            appendLine("-----BEGIN CERTIFICATE-----")
            repeat(40) { appendLine("A".repeat(80)) }
            append("-----END CERTIFICATE-----")
        }
        assertTrue(relayInvalid(ca = fat).ca!!.contains("太长"))
        val command = """
            -----BEGIN CERTIFICATE-----
            WCFG ssid lab
            -----END CERTIFICATE-----
        """.trimIndent()
        assertTrue(relayInvalid(ca = command).ca!!.contains("WCFG"))
    }

    @Test
    fun statusLineMatchesTheFirmwareFormat() {
        val board = parseBoardStatus("WSTAT mode=wifi ssid=1 url=1 token=0 ca=1")
        assertEquals("wifi", board!!.mode)
        assertTrue(board.ssid)
        assertFalse(board.token)
        assertTrue(board.ca)
        assertNull(parseBoardStatus("WSTAT mode=wifi"))
        assertTrue(explain("WERR need").contains("切到 Wi-Fi"))
        assertEquals("已保存到板子", replyLabel("WOK saved"))
        assertTrue(replyLabel("WSTAT mode=usb ssid=1 url=0 token=0 ca=0").contains("USB"))
    }

    private fun wifiPlan(
        ssid: String = "lab",
        password: String = "secret",
    ): Plan.Ready = ProvisionPlan.wifi(ssid, password) as Plan.Ready

    private fun relayPlan(
        url: String = DEFAULT_RELAY_URL,
        token: String = "1234567890abcdef",
        ca: String = SAMPLE,
    ): Plan.Ready = ProvisionPlan.relay(url, token, ca) as Plan.Ready

    private fun wifiInvalid(
        ssid: String = "lab",
        password: String = "secret",
    ): FieldError = (ProvisionPlan.wifi(ssid, password) as Plan.Invalid).fields

    private fun relayInvalid(
        url: String = DEFAULT_RELAY_URL,
        token: String = "1234567890abcdef",
        ca: String = SAMPLE,
    ): FieldError = (ProvisionPlan.relay(url, token, ca) as Plan.Invalid).fields

    private companion object {
        const val BODY = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
        val SAMPLE = """
            -----BEGIN CERTIFICATE-----
            $BODY
            -----END CERTIFICATE-----
        """.trimIndent()
    }
}
