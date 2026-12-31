package com.rajaneesh.automizer

import org.junit.Assert.assertEquals
import org.junit.Test

class NodeShizukuPolicyTest {
    @Test fun binderWithExplicitPermissionIsReady() {
        assertEquals(
            NodeShizukuReadiness.READY,
            NodeShizukuPolicy.classify(33, true, true, true, 4, 5),
        )
    }

    @Test fun runningBinderWithoutPermissionRequiresOwnerAuthorization() {
        assertEquals(
            NodeShizukuReadiness.SHIZUKU_NOT_AUTHORIZED,
            NodeShizukuPolicy.classify(33, true, true, false, 4, 4),
        )
    }

    @Test fun missingManagerRequiresSetup() {
        assertEquals(
            NodeShizukuReadiness.SETUP_REQUIRED,
            NodeShizukuPolicy.classify(33, false, false, false, -1, 4),
        )
    }

    @Test fun priorReadyServiceIsMarkedStoppedAfterReboot() {
        assertEquals(
            NodeShizukuReadiness.SHIZUKU_STOPPED_AFTER_REBOOT,
            NodeShizukuPolicy.classify(33, true, false, false, 4, 5),
        )
    }

    @Test fun sameBootWithoutBinderIsOnlyTemporarilyUnavailable() {
        assertEquals(
            NodeShizukuReadiness.TEMPORARILY_UNAVAILABLE,
            NodeShizukuPolicy.classify(33, true, false, false, 4, 4),
        )
    }

    @Test fun unknownBootCountNeverClaimsAReboot() {
        assertEquals(
            NodeShizukuReadiness.TEMPORARILY_UNAVAILABLE,
            NodeShizukuPolicy.classify(33, true, false, false, 4, -1),
        )
    }

    @Test fun wirelessDebuggingBootstrapIsUnsupportedBeforeAndroid11() {
        assertEquals(
            NodeShizukuReadiness.UNSUPPORTED,
            NodeShizukuPolicy.classify(29, true, false, false, -1, -1),
        )
    }

    @Test fun workingRootOrShellBinderRemainsUsableOnOlderAndroid() {
        assertEquals(
            NodeShizukuReadiness.READY,
            NodeShizukuPolicy.classify(29, true, true, true, -1, -1),
        )
    }

    @Test fun statusNamesRootAndAdbShellAccurately() {
        assertEquals("Shizuku is authorized with root identity (UID 0).",
            NodeShizukuStatus(NodeShizukuReadiness.READY, 0).detail)
        assertEquals("Shizuku is authorized with ADB shell identity (UID 2000).",
            NodeShizukuStatus(NodeShizukuReadiness.READY, 2000).detail)
    }
}
