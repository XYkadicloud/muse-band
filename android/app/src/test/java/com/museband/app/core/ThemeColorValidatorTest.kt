package com.museband.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ThemeColorValidatorTest {
    @Test
    fun acceptsSixDigitHexAndNormalizesLowercase() {
        assertEquals("#3482ff", ThemeColorValidator.normalize("#3482FF"))
        assertEquals("#abcdef", ThemeColorValidator.normalize("  #AbCdEf  "))
        assertTrue(ThemeColorValidator.isValid("#000000"))
        assertTrue(ThemeColorValidator.isValid("#FFFFFF"))
    }

    @Test
    fun rejectsInvalidFormats() {
        assertNull(ThemeColorValidator.normalize(""))
        assertNull(ThemeColorValidator.normalize("#fff"))
        assertNull(ThemeColorValidator.normalize("3482ff"))
        assertNull(ThemeColorValidator.normalize("#gggggg"))
        assertNull(ThemeColorValidator.normalize("#1234567"))
        assertNull(ThemeColorValidator.normalize("#12345678"))
        assertNull(ThemeColorValidator.normalize("#12345"))
        assertFalse(ThemeColorValidator.isValid("red"))
    }

    @Test
    fun presetsAreValidAndNormalized() {
        assertTrue(ThemeColorValidator.PRESETS.isNotEmpty())
        for (preset in ThemeColorValidator.PRESETS) {
            assertEquals(preset, ThemeColorValidator.normalize(preset))
        }
    }
}
