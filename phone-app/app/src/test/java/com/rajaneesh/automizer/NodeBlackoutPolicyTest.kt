package com.rajaneesh.automizer

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class NodeBlackoutPolicyTest {
    @Test fun allowsMinimumAndMaximumBoundedDurations() {
        assertTrue(NodeBlackoutPolicy.isValidDuration(30))
        assertTrue(NodeBlackoutPolicy.isValidDuration(300))
    }

    @Test fun rejectsZeroNegativeAndOverFiveMinuteDurations() {
        assertFalse(NodeBlackoutPolicy.isValidDuration(0))
        assertFalse(NodeBlackoutPolicy.isValidDuration(-1))
        assertFalse(NodeBlackoutPolicy.isValidDuration(301))
        assertFalse(NodeBlackoutPolicy.isValidDuration(3600))
    }
}
