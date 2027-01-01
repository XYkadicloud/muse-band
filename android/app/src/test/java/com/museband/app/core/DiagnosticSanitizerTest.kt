package com.museband.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DiagnosticSanitizerTest {
    @Test
    fun extractsOnlyWhitelistedFieldsAndDropsSecrets() {
        val json = """
            {
              "status": {"connected": true, "token": "SECRET_TOKEN"},
              "stats": {"framesIn": 2},
              "events": [
                {"dir": "tx", "type": "hello", "id": "frame-secret-id", "stage": "handshake", "bytes": 128, "latencyMs": 12,
                 "content": "top-secret-chat-text", "avatar_base64": "AAAAbase64", "preview": "批准详情"},
                {"dir": "rx", "type": "chat.send", "id": "frame-secret-id-2", "stage": "frame", "bytes": 512, "latencyMs": 30,
                 "content": "private message"}
              ]
            }
        """.trimIndent()

        val events = DiagnosticSanitizer.sanitizeDiagnosticsJson(json)
        assertEquals(2, events.size)

        assertEquals("out", events[0].direction)
        assertEquals("hello", events[0].type)
        assertEquals(128, events[0].bytes)
        assertEquals(12L, events[0].latencyMs)

        assertEquals("in", events[1].direction)
        assertEquals("chat.send", events[1].type)
        assertEquals(512, events[1].bytes)
        assertEquals(30L, events[1].latencyMs)

        val formatted = events.joinToString("\n") { DiagnosticSanitizer.formatLine(it) }
        assertTrue(formatted.contains("TX · hello · 128B · 12ms"))
        assertTrue(formatted.contains("RX · chat.send · 512B · 30ms"))
        assertFalse(formatted.contains("top-secret-chat-text"))
        assertFalse(formatted.contains("private message"))
        assertFalse(formatted.contains("AAAAbase64"))
        assertFalse(formatted.contains("SECRET_TOKEN"))
        assertFalse(formatted.contains("批准详情"))
        assertFalse(formatted.contains("frame-secret-id"))
    }

    @Test
    fun normalizesDirectionAndSanitizesType() {
        val out = DiagnosticSanitizer.sanitizeEventJson(
            """{"direction":"TX","type":"frame/with spaces","bytes":999999999999}""",
        )
        assertTrue(out != null)
        assertEquals("out", out!!.direction)
        assertEquals("framewithspaces", out.type)
        assertEquals(10_000_000, out.bytes)
    }

    @Test
    fun unknownDirectionBecomesSysAndNegativeClamped() {
        val ev = DiagnosticSanitizer.sanitizeEventJson(
            """{"direction":"weird","type":"ping","bytes":-5,"latency_ms":-1}""",
        )
        assertTrue(ev != null)
        assertEquals("sys", ev!!.direction)
        assertEquals(0, ev.bytes)
        assertEquals(0L, ev.latencyMs)
        assertTrue(DiagnosticSanitizer.formatLine(ev).startsWith("SYS · ping · 0B"))
    }

    @Test
    fun returnsNullForObjectWithoutAnyWhitelistedField() {
        assertNull(
            DiagnosticSanitizer.sanitizeEventJson("""{"content":"secret","token":"abc"}"""),
        )
        assertTrue(DiagnosticSanitizer.sanitizeDiagnosticsJson("").isEmpty())
        assertTrue(DiagnosticSanitizer.sanitizeDiagnosticsJson("{}").isEmpty())
    }

    @Test
    fun capsEventCount() {
        val json = (1..10).joinToString(",") {
            """{"direction":"in","type":"t$it","bytes":$it}"""
        }.let { "[$it]" }
        val events = DiagnosticSanitizer.sanitizeDiagnosticsJson(json, maxEvents = 3)
        assertEquals(3, events.size)
        assertEquals(listOf("t8", "t9", "t10"), events.map { it.type })
    }
}
