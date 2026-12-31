package com.rajaneesh.automizer

import org.junit.Assert.assertEquals
import org.junit.Test

class DebugSetupTest {
    @Test fun reportsBothDebuggingTransports() {
        assertEquals(
            AndroidDebuggingStatus(true, false),
            parseAndroidDebuggingStatus(1, 0),
        )
    }

    @Test fun preservesUnavailableSettingsAsUnknown() {
        assertEquals(
            AndroidDebuggingStatus(null, true),
            parseAndroidDebuggingStatus(null, 1),
        )
    }

    @Test fun treatsAnyNonZeroSettingAsEnabled() {
        assertEquals(
            AndroidDebuggingStatus(false, true),
            parseAndroidDebuggingStatus(0, 2),
        )
    }
}