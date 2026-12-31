package com.rajaneesh.automizer

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PowerStateTest {
    @Test fun parsesNoPendingSchedule() {
        val state = parsePcPowerState(null, null, false)
        assertNull(state.sleepAt)
        assertNull(state.wakeAt)
        assertFalse(state.unlock)
    }

    @Test fun parsesOneShotSleepAndWakeTimes() {
        val state = parsePcPowerState("2026-12-31T23:00:00", "2027-01-01T07:00:00", true)
        assertEquals("2026-12-31T23:00:00", state.sleepAt)
        assertEquals("2027-01-01T07:00:00", state.wakeAt)
        assertTrue(state.unlock)
    }

    @Test fun boundsHibernateDuration() {
        assertEquals(2, hibernateMinutes("0", "2"))
        assertEquals(1440, hibernateMinutes("24", "0"))
        assertEquals(90, hibernateMinutes("1", "30"))
        assertNull(hibernateMinutes("0", "1"))
        assertNull(hibernateMinutes("24", "1"))
        assertNull(hibernateMinutes("1", "60"))
        assertNull(hibernateMinutes("-1", "10"))
    }
}