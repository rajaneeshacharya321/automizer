package com.rajaneesh.automizer

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class NodeSetupPolicyTest {
    @Test fun setupRequiresPersistentStorageReadGrant() {
        assertFalse(NodeSetupPolicy.canFinish(storageRead = false, canInstallUpdates = true, serverEnrolled = true))
    }

    @Test fun setupRequiresUpdateInstallPermission() {
        assertFalse(NodeSetupPolicy.canFinish(storageRead = true, canInstallUpdates = false, serverEnrolled = true))
    }

    @Test fun setupRequiresServerEnrollment() {
        assertFalse(NodeSetupPolicy.canFinish(storageRead = true, canInstallUpdates = true, serverEnrolled = false))
    }

    @Test fun setupCompletesOnlyWhenAllRequiredGrantsAndEnrollmentExist() {
        assertTrue(NodeSetupPolicy.canFinish(storageRead = true, canInstallUpdates = true, serverEnrolled = true))
    }
}
