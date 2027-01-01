package com.museband.app.bluetooth

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingMessagesTest {
    @Test
    fun mapsKnownStatusesAndErrors() {
        assertEquals("配对完成，已通过认证", PairingMessages.describe("auth_ok"))
        assertEquals("手机已确认配对，正在写入凭证", PairingMessages.describe("pairing_confirmed"))
        assertEquals("配对尚未加密，请重新确认配对", PairingMessages.describe("error_encryption_required"))
        assertEquals("配对数据解密失败，请重试", PairingMessages.describe("error_pairing_decrypt"))
        assertEquals("手环已连接 Wi-Fi", PairingMessages.describe("wifi_connected"))
    }

    @Test
    fun handlesNullBlankAndUnknownCodes() {
        assertEquals(PairingMessages.UNKNOWN, PairingMessages.describe(null))
        assertEquals(PairingMessages.UNKNOWN, PairingMessages.describe("  "))
        assertEquals("配对状态：some_new_code", PairingMessages.describe(" SOME_NEW_CODE "))
    }

    @Test
    fun classifiesErrorsAndSuccesses() {
        assertTrue(PairingMessages.isError("error_pairing_invalid_hello"))
        assertTrue(PairingMessages.isError("wifi_failed"))
        assertFalse(PairingMessages.isError("wifi_connecting"))
        assertFalse(PairingMessages.isError(null))
        assertTrue(PairingMessages.isSuccess("auth_ok"))
        assertTrue(PairingMessages.isSuccess("pairing_confirmed"))
        assertFalse(PairingMessages.isSuccess("wifi_connected"))
    }

    @Test
    fun extractsStatusFromEventJson() {
        assertEquals("auth_ok", PairingMessages.statusFromEventJson("""{"status":"auth_ok","generation":2}"""))
        assertEquals("pairing_confirmed", PairingMessages.statusFromEventJson("""{"type": "pairing_confirmed"}"""))
        assertNull(PairingMessages.statusFromEventJson("not json"))
        assertNull(PairingMessages.statusFromEventJson(null))
    }
}
