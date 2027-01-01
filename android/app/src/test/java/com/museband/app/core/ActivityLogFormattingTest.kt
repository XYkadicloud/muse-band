package com.museband.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ActivityLogFormattingTest {
    @Test
    fun formatLineIncludesAllWhitelistedFields() {
        val event = SanitizedEvent(direction = "in", type = "reply", bytes = 1024, latencyMs = 45L)
        val line = DiagnosticSanitizer.formatLine(event)
        assertEquals("RX · reply · 1024B · 45ms", line)
    }

    @Test
    fun formatLineWithoutLatencyOmitsLatencySuffix() {
        val event = SanitizedEvent(direction = "out", type = "ping", bytes = 0, latencyMs = null)
        assertEquals("TX · ping · 0B", DiagnosticSanitizer.formatLine(event))
    }

    @Test
    fun sanitizedEventHoldsOnlyWhitelistedFields() {
        val parsed = DiagnosticSanitizer.sanitizeEventJson(
            """{"direction":"in","type":"approval","bytes":42,"latency_ms":7,"detail":"secret detail"}""",
        )
        assertNotNull(parsed)
        val line = DiagnosticSanitizer.formatLine(parsed!!)
        assertTrue(line.contains("approval"))
        assertTrue(!line.contains("secret detail"))
    }
}
